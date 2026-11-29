import asyncio
import time
import json
import os
from datetime import datetime, timedelta, timezone
import db_manager
from engine_async import run_scan_for_expansion, run_collect_for_expansion
from catalog_sync import perform_global_catalog_sync, check_new_expansions

# STATO GLOBALE PER REAL-TIME
current_settings = {}
trigger_event = asyncio.Event()
main_loop = None

def setup_listeners():
    """Configura i listener locali (poll SQLite) per reagire ai cambiamenti settings/status."""
    def on_settings_change(doc_snapshot, changes, read_time):
        global current_settings
        if not doc_snapshot: return
        
        new_settings = doc_snapshot[0].to_dict()
        current_settings.update(new_settings)
        
        # Se è stato attivato il trigger manuale, sveglia il loop
        if new_settings.get("force_run_trigger"):
            print("[LocalDB] ⚡ Trigger manuale rilevato!")
            if main_loop:
                main_loop.call_soon_threadsafe(trigger_event.set)

    def on_status_change(doc_snapshot, changes, read_time):
        if not doc_snapshot: return
        status = doc_snapshot[0].to_dict().get("is_running", False)
        print(f"[LocalDB] Stato server cambiato: {'ON' if status else 'OFF'}")
        if status and main_loop:
            main_loop.call_soon_threadsafe(trigger_event.set)

    db_manager.settings_ref.on_snapshot(on_settings_change)
    db_manager.server_status_ref.on_snapshot(on_status_change)
    print("[LocalDB] Listeners locali attivati (poll 1s).")

async def crawler_loop():
    """
    Loop principale del Crawler Server (Real-Time).
    Attende un segnale (Evento) o lo scadere della pausa programmata.
    """
    global main_loop, current_settings
    main_loop = asyncio.get_running_loop()
    
    print("=== Avvio Crawler Sniper Service (Real-Time) ===")
    
    # Inizializzazione dati
    current_settings = db_manager.get_crawler_settings()
    setup_listeners()
    
    last_run_time = 0

    while True:
        is_running = db_manager.get_server_status() # Check di sicurezza
        pause_hours = current_settings.get("cycle_pause_hours", 6)
        mode = current_settings.get("execution_mode", "continuous")
        
        if not is_running:
            print("[Crawler] Server in pausa (OFF). In attesa di 'ON'...")
            trigger_event.clear()
            await trigger_event.wait()
            continue

        # Calcolo tempo rimanente per la prossima scansione ciclica
        now_ts = time.time()
        time_to_wait = max(0, (pause_hours * 3600) - (now_ts - last_run_time))
        
        # Attendiamo il segnale o il timeout del ciclo
        should_run = False
        
        if current_settings.get("force_run_trigger"):
            should_run = True
        else:
            try:
                # Aspetta l'evento (Force Run) o il Timeout (Ciclo normale)
                if time_to_wait > 0:
                    await asyncio.wait_for(trigger_event.wait(), timeout=time_to_wait)
                    # Se arriviamo qui prima del timeout, è un force run o altro trigger
                    should_run = True
                else:
                    should_run = True
            except asyncio.TimeoutError:
                # È scaduto il tempo: è ora del ciclo normale
                should_run = True

        if should_run:
            # Pulizia trigger manuale
            is_manual_trigger = current_settings.get("force_run_trigger", False)
            if is_manual_trigger:
                db_manager.set_force_run(False)
                current_settings["force_run_trigger"] = False
            
            trigger_event.clear()
            
            try:
                # Check se serve un aggiornamento totale del catalogo (1 volta al giorno in PT)
                last_sync = db_manager.get_last_catalog_sync()
                force_full_sync = False
                
                now_pt = datetime.now(timezone(timedelta(hours=-7)))
                if is_manual_trigger or not last_sync:
                    force_full_sync = True
                else:
                    if hasattr(last_sync, "astimezone"):
                        last_sync_pt = last_sync.astimezone(timezone(timedelta(hours=-7)))
                    else:
                        last_sync_pt = last_sync
                    
                    if now_pt.date() > last_sync_pt.date():
                        force_full_sync = True
                
                if force_full_sync:
                    db_manager.reset_daily_quota() # Opzionale, get_quota_usage lo fa già ma qui è esplicito
                
                await run_full_maintenance_cycle(current_settings, force_full_sync)
                last_run_time = time.time()
                db_manager.update_last_run()
            except Exception as e:
                print(f"[Crawler] Errore critico nel ciclo: {e}")
                await asyncio.sleep(60) # Pausa in caso di errore ripetitivo

async def run_full_maintenance_cycle(settings, force_full_sync: bool = False):
    """Esegue una scansione completa: Catalogo -> Sniper Alert."""
    verbose = settings.get("is_verbose", True)
    exp_pause = settings.get("expansion_pause_seconds", 2)
    w_limit = settings.get("quota_write_limit", 18000)
    r_limit = settings.get("quota_read_limit", 48000)
    
    # Parametri Sniper e Filtri Cloud
    gap_pct_threshold = settings.get("min_gap_pct", 150) / 100 + 1 # es 150% -> 2.5 ratio
    gap_euro_threshold = settings.get("min_gap_euro", 100)
    use_visibility = settings.get("use_visibility_filter", True)
    global_filters = dict(settings.get("global_filters", {}) or {})
    # CT Zero + tier spedizione: chiavi top-level settings → motore sniper
    global_filters.setdefault("only_zero", settings.get("only_zero", False))
    global_filters.setdefault("shipping_tier1", settings.get("shipping_tier1", 3.60))
    global_filters.setdefault("shipping_tier2", settings.get("shipping_tier2", 7.90))
    global_filters.setdefault("shipping_tier3", settings.get("shipping_tier3", 16.60))

    msg = "🚀 INIZIO CICLO SNIPER"
    db_manager.update_crawler_activity(msg)
    db_manager.add_remote_log(msg, "info")
    
    # 1. Sincronizzazione Catalogo (Autonoma)
    sync_msg = "Sincronizzazione COMPLETA catalogo..." if force_full_sync else "Sincronizzazione catalogo (solo nuove)..."
    db_manager.update_crawler_activity(sync_msg)
    
    report = await perform_global_catalog_sync(15, force_update_all=force_full_sync)
    
    # Invia log di eventuali aggiornamenti del catalogo
    if report.get("new_exps"):
        db_manager.add_remote_log(f"📦 Trovate {len(report['new_exps'])} NUOVE espansioni.", "info")
    if report.get("updated_exps"):
        for u in report["updated_exps"]:
            db_manager.add_remote_log(f"🔄 Aggiornata '{u['name']}': +{u['added_cards']} carte.", "info") 
    
    # 2. Espansioni dal DB locale (rispetta filtro visibilità)
    expansions = db_manager.get_active_expansions(15, only_visible=use_visibility)
    
    if not expansions:
        db_manager.update_crawler_activity("Nessuna espansione visibile.", "idle")
        db_manager.add_remote_log("⚠️ Nessuna espansione visibile trovata.", "error")
        return

    # 3. Scansione Prezzi & Alert (solo log locale — niente Telegram)
    quota = db_manager.get_quota_usage()

    total_exp = len(expansions)
    for i, exp in enumerate(expansions):
        if not db_manager.get_server_status(): 
            db_manager.add_remote_log("🛑 Arresto manuale ricevuto.", "info")
            break
        
        if quota.get("writes", 0) > w_limit or quota.get("reads", 0) > r_limit:
            db_manager.add_remote_log("🚨 Limite quota raggiunto. Stop.", "error")
            break

        exp_id = exp["id"]
        status_msg = f"Scansione [{i+1}/{total_exp}]: {exp['name']}"
        db_manager.update_crawler_activity(status_msg)
        if verbose: db_manager.add_remote_log(f"🔍 {status_msg}", "info")
        
        try:
            # Passiamo i filtri globali al motore di ricerca
            deals = await run_scan_for_expansion(exp_id, filters=global_filters)
            if deals:
                for deal in deals:
                    p1 = deal['price1']
                    p2 = deal.get('price2', p1)
                    
                    if p1 <= 0: continue
                    
                    # Condizioni Sniper (OR)
                    ratio = p2 / p1
                    diff_abs = p2 - p1
                    
                    if ratio >= gap_pct_threshold or diff_abs >= gap_euro_threshold:
                        # Controllo Anti-Spam (Prezzo cambiato?)
                        bp_id = deal['blueprint_id']
                        lang = deal['language']
                        
                        if db_manager.is_alert_new(bp_id, lang, p1):
                            diff_pct_print = round((ratio - 1) * 100, 1)
                            
                            alert_data = {
                                "name": deal['card_name'],
                                "expansion": exp['name'],
                                "p1": p1,
                                "p2": p2,
                                "diff_pct": diff_pct_print,
                                "diff_abs": round(diff_abs, 2),
                                "url": deal['url'],
                                "img_url": deal['image_url']
                            }
                            
                            log_msg = f"🎯 SNIPER! {deal['card_name']} ({p1}€ -> {p2}€) | {alert_data.get('url', '')}"
                            db_manager.add_remote_log(log_msg, "deal")
            
            await asyncio.sleep(exp_pause)
        except Exception as e:
            db_manager.add_remote_log(f"❌ Errore in {exp['name']}: {e}", "error")

    db_manager.update_crawler_activity("Ciclo completato. In attesa.", "idle")
    db_manager.add_remote_log("✅ FINE CICLO SNIPER.", "info")

if __name__ == "__main__":
    import sys
    
    # Se passiamo l'argomento --once, eseguiamo un solo ciclo e usciamo
    # Utile per GitHub Actions
    if "--once" in sys.argv:
        async def run_once():
            print("=== Esecuzione Singola Crawler (Modalità GitHub Actions) ===")
            settings = db_manager.get_crawler_settings()
            # Forza l'accensione temporanea per questo ciclo se vogliamo che ignori lo switch off
            # Oppure rispettiamo lo switch:
            if not db_manager.get_server_status():
                print("[Crawler] Il server è impostato su OFF nel DB locale. Esco.")
                return
            
            await run_full_maintenance_cycle(settings, force_full_sync=False)
            print("=== Ciclo completato. Fine esecuzione. ===")
            
        asyncio.run(run_once())
    else:
        # Loop continuo originale
        asyncio.run(crawler_loop())
