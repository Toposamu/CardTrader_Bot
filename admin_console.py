import tkinter as tk
from tkinter import ttk, messagebox
import threading
import asyncio
import re
import db_manager
from catalog_sync import check_new_expansions, sync_expansion_cards

# ---------------------------------------------------------------------------
# Colori per il log
# ---------------------------------------------------------------------------
COLORS = {
    "info":  "#4FC3F7",   # Azzurro
    "deal":  "#66BB6A",   # Verde brillante
    "scan":  "#FFA726",   # Arancione
    "error": "#EF5350",   # Rosso
    "wait":  "#AB47BC",   # Viola
    "system":"#B0BEC5",   # Grigio chiaro
}

class AdminConsole(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title("Sniper Bot — Centro di Comando")
        self.geometry("1400x900")
        self.minsize(900, 600)
        self.configure(bg="#1E1E2E")
        self.server_is_running = False

        # Stile globale
        style = ttk.Style()
        style.theme_use("clam")

        style.configure(".", background="#1E1E2E", foreground="#FFFFFF", font=("Segoe UI", 10))
        style.configure("TLabelframe", background="#1E1E2E", foreground="#89B4FA", font=("Segoe UI", 10, "bold"))
        style.configure("TLabelframe.Label", background="#1E1E2E", foreground="#89B4FA")
        style.configure("TLabel", background="#1E1E2E", foreground="#FFFFFF")
        style.configure("TCheckbutton", background="#1E1E2E", foreground="#FFFFFF")
        style.configure("TButton", padding=5, font=("Segoe UI", 10))
        
        # Entry Style - Massimo Contrasto
        style.configure("TEntry", 
                        fieldbackground="#000000", 
                        foreground="#00FF00",  # Testo verde su nero (stile terminale, altissimo contrasto)
                        insertcolor="#FFFFFF", 
                        bordercolor="#89B4FA", 
                        padding=5)
        style.map("TEntry", 
                  fieldbackground=[("focus", "#11111B")],
                  foreground=[("disabled", "#585B70")])
        
        style.configure("Title.TLabel", font=("Segoe UI", 14, "bold"), foreground="#F9E2AF", background="#1E1E2E")
        style.configure("Status.TLabel", font=("Segoe UI", 12, "bold"), foreground="#A6E3A1", background="#1E1E2E")
        style.configure("Small.TLabel", font=("Segoe UI", 9, "italic"), foreground="#BAC2DE", background="#1E1E2E")

        style.configure("Accent.TButton", background="#89B4FA", foreground="#1E1E2E", font=("Segoe UI", 10, "bold"))
        style.map("Accent.TButton", background=[("active", "#74C7EC")])

        style.configure("Danger.TButton", background="#F38BA8", foreground="#1E1E2E", font=("Segoe UI", 9, "bold"))
        style.map("Danger.TButton", background=[("active", "#EF5350")])

        # ===================================================================
        # LAYOUT PRINCIPALE: 2 colonne (PanedWindow)
        # ===================================================================
        paned = ttk.PanedWindow(self, orient=tk.HORIZONTAL)
        paned.pack(fill=tk.BOTH, expand=True, padx=8, pady=8)

        # --- Colonna SINISTRA (Controlli) ---
        left_panel = ttk.Frame(paned)
        paned.add(left_panel, weight=3)

        # Canvas scrollabile per la colonna sinistra
        canvas = tk.Canvas(left_panel, bg="#1E1E2E", highlightthickness=0)
        scrollbar = ttk.Scrollbar(left_panel, orient=tk.VERTICAL, command=canvas.yview)
        self.left_scroll_frame = ttk.Frame(canvas)

        self.left_scroll_frame.bind("<Configure>", lambda e: canvas.configure(scrollregion=canvas.bbox("all")))
        canvas.create_window((0, 0), window=self.left_scroll_frame, anchor="nw")
        canvas.configure(yscrollcommand=scrollbar.set)

        canvas.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        scrollbar.pack(side=tk.RIGHT, fill=tk.Y)

        # Mousewheel su canvas
        canvas.bind_all("<MouseWheel>", lambda e: canvas.yview_scroll(int(-1*(e.delta/120)), "units"))

        self._build_left_panel(self.left_scroll_frame)

        # --- Colonna DESTRA (Activity Log) ---
        right_panel = ttk.Frame(paned)
        paned.add(right_panel, weight=2)
        self._build_right_panel(right_panel)

        # Avvio caricamento dati
        self.after(300, self.load_settings)
        self.after(600, self.refresh_quota)
        self.after(1000, self.status_refresh_loop)
        self.after(1500, self._start_log_listener)

        self.log("Console Admin avviata.", "system")

    # ===================================================================
    # COSTRUZIONE COLONNA SINISTRA
    # ===================================================================
    def _build_left_panel(self, parent):
        ttk.Label(parent, text="⚡ Pannello di Controllo", style="Title.TLabel").pack(pady=(5, 10), anchor=tk.W, padx=5)

        # ----- Stato Server -----
        f_status = ttk.LabelFrame(parent, text="Stato Crawler Server", padding=8)
        f_status.pack(fill=tk.X, padx=5, pady=5)

        row_status = ttk.Frame(f_status)
        row_status.pack(fill=tk.X)

        self.lbl_server_status = ttk.Label(row_status, text="Stato: ...", style="Status.TLabel")
        self.lbl_server_status.pack(side=tk.LEFT, padx=5)

        self.btn_toggle_server = ttk.Button(row_status, text="ACCENDI", command=self.toggle_server, style="Accent.TButton")
        self.btn_toggle_server.pack(side=tk.RIGHT, padx=5)

        row_info = ttk.Frame(f_status)
        row_info.pack(fill=tk.X, pady=(4, 0))

        self.lbl_last_run = ttk.Label(row_info, text="Ultimo Controllo: ---", style="Small.TLabel")
        self.lbl_last_run.pack(side=tk.LEFT, padx=5)

        self.lbl_current_task = ttk.Label(row_info, text="", style="Small.TLabel")
        self.lbl_current_task.pack(side=tk.RIGHT, padx=5)

        row_db = ttk.Frame(f_status)
        row_db.pack(fill=tk.X, pady=(2, 0))
        self.lbl_last_catalog = ttk.Label(row_db, text="Ultimo Agg. Database: ---", style="Small.TLabel", foreground="#F9E2AF")
        self.lbl_last_catalog.pack(side=tk.LEFT, padx=5)

        # ----- Quota Firebase -----
        f_quota = ttk.LabelFrame(parent, text="Firebase Quota", padding=8)
        f_quota.pack(fill=tk.X, padx=5, pady=5)

        row_q = ttk.Frame(f_quota)
        row_q.pack(fill=tk.X)

        self.lbl_reads = ttk.Label(row_q, text="Letture: ...")
        self.lbl_reads.pack(side=tk.LEFT, padx=5)

        self.lbl_writes = ttk.Label(row_q, text="Scritture: ...")
        self.lbl_writes.pack(side=tk.LEFT, padx=15)

        ttk.Button(row_q, text="🔄", command=self.refresh_quota, width=3).pack(side=tk.RIGHT, padx=5)

        # ----- Impostazioni Crawler -----
        f_settings = ttk.LabelFrame(parent, text="Impostazioni Crawler", padding=8)
        f_settings.pack(fill=tk.X, padx=5, pady=5)

        # Riga 1
        r1 = ttk.Frame(f_settings)
        r1.pack(fill=tk.X, pady=2)
        ttk.Label(r1, text="Ciclo (ore):").pack(side=tk.LEFT, padx=5)
        self.entry_cycle_pause = ttk.Entry(r1, width=5)
        self.entry_cycle_pause.pack(side=tk.LEFT, padx=3)

        ttk.Label(r1, text="Pausa Esp. (sec):").pack(side=tk.LEFT, padx=10)
        self.entry_exp_pause = ttk.Entry(r1, width=5)
        self.entry_exp_pause.pack(side=tk.LEFT, padx=3)

        # Riga 2
        r2 = ttk.Frame(f_settings)
        r2.pack(fill=tk.X, pady=2)
        ttk.Label(r2, text="Max Scritture:").pack(side=tk.LEFT, padx=5)
        self.entry_write_limit = ttk.Entry(r2, width=7)
        self.entry_write_limit.pack(side=tk.LEFT, padx=3)

        ttk.Label(r2, text="Max Letture:").pack(side=tk.LEFT, padx=10)
        self.entry_read_limit = ttk.Entry(r2, width=7)
        self.entry_read_limit.pack(side=tk.LEFT, padx=3)

        # Riga 3
        r3 = ttk.Frame(f_settings)
        r3.pack(fill=tk.X, pady=2)
        self.var_verbose = tk.BooleanVar(value=True)
        ttk.Checkbutton(r3, text="Log Verboso", variable=self.var_verbose).pack(side=tk.LEFT, padx=5)

        ttk.Label(r3, text="Modo:").pack(side=tk.LEFT, padx=10)
        self.combo_mode = ttk.Combobox(r3, values=["continuous", "daily"], width=10, state="readonly")
        self.combo_mode.pack(side=tk.LEFT, padx=3)

        ttk.Label(r3, text="Ora Sync:").pack(side=tk.LEFT, padx=10)
        self.entry_sync_time = ttk.Entry(r3, width=6)
        self.entry_sync_time.pack(side=tk.LEFT, padx=3)

        # ----- Sniper Thresholds -----
        f_sniper = ttk.LabelFrame(parent, text="🎯 Soglie Sniper (Alerts Telegram)", padding=8)
        f_sniper.pack(fill=tk.X, padx=5, pady=5)

        rs = ttk.Frame(f_sniper)
        rs.pack(fill=tk.X, pady=2)
        ttk.Label(rs, text="Gap Min (%):").pack(side=tk.LEFT, padx=5)
        self.entry_gap_pct = ttk.Entry(rs, width=7)
        self.entry_gap_pct.pack(side=tk.LEFT, padx=3)

        ttk.Label(rs, text="Gap Min (€):").pack(side=tk.LEFT, padx=10)
        self.entry_gap_euro = ttk.Entry(rs, width=7)
        self.entry_gap_euro.pack(side=tk.LEFT, padx=3)

        self.var_use_visibility = tk.BooleanVar(value=True)
        ttk.Checkbutton(f_sniper, text="Solo espansioni 'VISIBILI' (Console Test)", variable=self.var_use_visibility).pack(anchor=tk.W, padx=5, pady=2)

        # Riga Nuova: CardTrader Zero & Shipping Tiers
        rz = ttk.Frame(f_sniper)
        rz.pack(fill=tk.X, pady=2)
        self.var_only_zero = tk.BooleanVar(value=False)
        ttk.Checkbutton(rz, text="Cerca SOLO CardTrader Zero (Hub)", variable=self.var_only_zero).pack(side=tk.LEFT, padx=5)
        
        self.var_exclude_graded = tk.BooleanVar(value=False)
        ttk.Checkbutton(rz, text="Escludi Carte Gradate", variable=self.var_exclude_graded).pack(side=tk.LEFT, padx=10)
        
        rt = ttk.Frame(f_sniper)
        rt.pack(fill=tk.X, pady=2)
        ttk.Label(rt, text="Sped. (<20€):").pack(side=tk.LEFT, padx=5)
        self.entry_shipping_t1 = ttk.Entry(rt, width=5)
        self.entry_shipping_t1.pack(side=tk.LEFT, padx=2)
        ttk.Label(rt, text="Sped. (20-100€):").pack(side=tk.LEFT, padx=10)
        self.entry_shipping_t2 = ttk.Entry(rt, width=5)
        self.entry_shipping_t2.pack(side=tk.LEFT, padx=2)
        ttk.Label(rt, text="Sped. (>100€):").pack(side=tk.LEFT, padx=10)
        self.entry_shipping_t3 = ttk.Entry(rt, width=5)
        self.entry_shipping_t3.pack(side=tk.LEFT, padx=2)

        # ----- Filtri Globali Sniper -----
        f_filters = ttk.LabelFrame(parent, text="🌐 Filtri Globali Sniper", padding=8)
        f_filters.pack(fill=tk.X, padx=5, pady=5)

        # Lingue
        ttk.Label(f_filters, text="Lingue attive:").pack(anchor=tk.W, padx=5)
        self.lang_row = ttk.Frame(f_filters)
        self.lang_row.pack(fill=tk.X, padx=5, pady=2)
        self.lang_vars = {} # Verranno popolati in _update_settings_ui

        # Range prezzo
        price_row = ttk.Frame(f_filters)
        price_row.pack(fill=tk.X, padx=5, pady=2)
        ttk.Label(price_row, text="Prezzo Min (€):").pack(side=tk.LEFT, padx=5)
        self.entry_price_min = ttk.Entry(price_row, width=7)
        self.entry_price_min.pack(side=tk.LEFT, padx=3)
        ttk.Label(price_row, text="Prezzo Max (€):").pack(side=tk.LEFT, padx=10)
        self.entry_price_max = ttk.Entry(price_row, width=7)
        self.entry_price_max.pack(side=tk.LEFT, padx=3)

        # ----- Salva Tutto -----
        ttk.Button(parent, text="💾 SALVA CONFIGURAZIONE", command=self.save_settings, style="Accent.TButton").pack(fill=tk.X, padx=5, pady=8)

        # ----- Azioni Manuali -----
        f_actions = ttk.LabelFrame(parent, text="Azioni Manuali", padding=8)
        f_actions.pack(fill=tk.X, padx=5, pady=5)

        row_act = ttk.Frame(f_actions)
        row_act.pack(fill=tk.X, pady=2)

        self.btn_force_run = ttk.Button(row_act, text="🚀 AVVIA SNIPER SCAN ORA", command=self.trigger_manual_run, style="Accent.TButton")
        self.btn_force_run.pack(side=tk.LEFT, padx=5, fill=tk.X, expand=True)

        self.btn_test_tg = ttk.Button(row_act, text="✈️ Test TG", command=self.test_telegram)
        self.btn_test_tg.pack(side=tk.LEFT, padx=5)

        row_tg = ttk.Frame(f_actions)
        row_tg.pack(fill=tk.X, pady=4)
        self.btn_open_tg_console = ttk.Button(row_tg, text="📢 APRI CONSOLE TELEGRAM BOT", command=self.open_telegram_console, style="Accent.TButton")
        self.btn_open_tg_console.pack(fill=tk.X, padx=5)

        # Catalogo
        row_cat = ttk.Frame(f_actions)
        row_cat.pack(fill=tk.X, pady=4)
        ttk.Label(row_cat, text="ID Gioco:").pack(side=tk.LEFT, padx=5)
        self.entry_game_id = ttk.Entry(row_cat, width=5)
        self.entry_game_id.insert(0, "15")
        self.entry_game_id.pack(side=tk.LEFT, padx=3)
        self.btn_check_expansions = ttk.Button(row_cat, text="Aggiorna Database Catalogo", command=self.check_expansions)
        self.btn_check_expansions.pack(side=tk.LEFT, padx=5)

    # ===================================================================
    # COSTRUZIONE COLONNA DESTRA (LOG)
    # ===================================================================
    def _build_right_panel(self, parent):
        ttk.Label(parent, text="📡 Activity Log (Real-Time)", style="Title.TLabel").pack(pady=(5, 5), anchor=tk.W, padx=5)

        # Barra stato attuale
        self.lbl_live_status = ttk.Label(parent, text="⏸  In attesa...", style="Small.TLabel", font=("Segoe UI", 9))
        self.lbl_live_status.pack(anchor=tk.W, padx=10, pady=(0, 5))

        # Text widget con colori
        self.log_text = tk.Text(parent, bg="#11111B", fg="#CDD6F4", font=("Consolas", 9),
                                state="disabled", wrap=tk.WORD, relief=tk.FLAT,
                                insertbackground="#CDD6F4", selectbackground="#45475A",
                                padx=8, pady=8)
        self.log_text.pack(fill=tk.BOTH, expand=True, padx=5, pady=(0, 5))

        # Configura i tag colore
        for tag, color in COLORS.items():
            self.log_text.tag_configure(tag, foreground=color)
        self.log_text.tag_configure("timestamp", foreground="#585B70")

        # Bottone di pulizia
        ttk.Button(parent, text="🗑️ Pulisci Log", command=self.clear_log).pack(anchor=tk.E, padx=5, pady=(0, 5))

    # ===================================================================
    # LOGGING
    # ===================================================================
    def log(self, message, log_type="system"):
        from datetime import datetime
        ts = datetime.now().strftime("%H:%M:%S")

        self.log_text.config(state="normal")
        self.log_text.insert(tk.END, f"[{ts}] ", "timestamp")
        self.log_text.insert(tk.END, message + "\n", log_type)
        self.log_text.see(tk.END)
        self.log_text.config(state="disabled")

    def clear_log(self):
        self.log_text.config(state="normal")
        self.log_text.delete("1.0", tk.END)
        self.log_text.config(state="disabled")

    # ===================================================================
    # LISTENER REAL-TIME PER LOG REMOTI
    # ===================================================================
    def _start_log_listener(self):
        """Ascolta i cambiamenti di stato del crawler per il Live Status."""
        def on_status_change(doc_snapshot, changes, read_time):
            if not doc_snapshot:
                return
            data = doc_snapshot[0].to_dict()
            msg = data.get("current_msg", "")
            status = data.get("current_status", "idle")
            
            if status == "running":
                icon = "🟢"
            elif status == "idle":
                icon = "⏸ "
            else:
                icon = "⚪"

            # Aggiorna ultimo run se presente
            lr = data.get("last_run")
            
            def update_ui():
                self.lbl_live_status.config(text=f"{icon}  {msg}" if msg else f"{icon}  In attesa...")
                if lr:
                    from datetime import datetime
                    dt = lr if isinstance(lr, datetime) else datetime.fromtimestamp(lr.timestamp())
                    self.lbl_last_run.config(text=f"Ultimo: {dt.strftime('%d/%m %H:%M:%S')}")
                # Log automatico se il messaggio è nuovo
                if msg and hasattr(self, '_last_live_msg') and msg != self._last_live_msg:
                    log_type = "scan" if "Scansione" in msg else ("deal" if "SNIPER" in msg else "info")
                    self.log(msg, log_type)
                self._last_live_msg = msg

            self.after(0, update_ui)

        self._last_live_msg = ""
        try:
            db_manager.status_ref.on_snapshot(on_status_change)
            self.log("Listener Real-Time attivato.", "info")
        except Exception as e:
            self.log(f"Errore listener: {e}", "error")

    # ===================================================================
    # STATUS & REFRESH
    # ===================================================================
    def status_refresh_loop(self):
        threading.Thread(target=self._refresh_status_thread, daemon=True).start()
        self.after(30000, self.status_refresh_loop)

    def _refresh_status_thread(self):
        status = db_manager.get_server_status()
        self.after(0, self._update_status_ui, status)

    def _update_status_ui(self, is_running):
        if is_running:
            self.lbl_server_status.config(text="● ONLINE", foreground="#A6E3A1")
            self.btn_toggle_server.config(text="SPEGNI", style="Danger.TButton")
            self.server_is_running = True
        else:
            self.lbl_server_status.config(text="● OFFLINE", foreground="#F38BA8")
            self.btn_toggle_server.config(text="ACCENDI", style="Accent.TButton")
            self.server_is_running = False

    def toggle_server(self):
        new_status = not self.server_is_running
        self.log(f"Impostazione server: {'ON' if new_status else 'OFF'}...", "system")
        threading.Thread(target=self._set_status_thread, args=(new_status,), daemon=True).start()

    def _set_status_thread(self, status):
        db_manager.set_server_status(status)
        self.after(0, self._update_status_ui, status)
        msg = f"Server {'AVVIATO ✅' if status else 'FERMATO 🛑'}"
        self.after(0, self.log, msg, "info")

    # ===================================================================
    # QUOTA
    # ===================================================================
    def refresh_quota(self):
        threading.Thread(target=self._fetch_quota, daemon=True).start()

    def _fetch_quota(self):
        quota = db_manager.get_quota_usage()
        self.after(0, self._update_quota_ui, quota)

    def _update_quota_ui(self, quota):
        r = quota.get("reads", 0)
        w = quota.get("writes", 0)
        r_color = "#EF5350" if r > 40000 else "#CDD6F4"
        w_color = "#EF5350" if w > 16000 else "#CDD6F4"
        self.lbl_reads.config(text=f"Letture: {r}/50k", foreground=r_color)
        self.lbl_writes.config(text=f"Scritture: {w}/20k", foreground=w_color)

    # ===================================================================
    # CATALOGO
    # ===================================================================
    def check_expansions(self):
        try:
            game_id = int(self.entry_game_id.get())
            self.btn_check_expansions.config(state=tk.DISABLED)
            self.log(f"Aggiornamento COMPLETO database per gioco {game_id}...", "scan")
            threading.Thread(target=self._run_check_expansions, args=(game_id,), daemon=True).start()
        except ValueError:
            messagebox.showerror("Errore", "ID Gioco deve essere un numero.")

    def _run_check_expansions(self, game_id):
        from catalog_sync import perform_global_catalog_sync
        
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)
        try:
            report = loop.run_until_complete(perform_global_catalog_sync(game_id, force_update_all=True))
            
            # Formattazione del report
            new_exps = report.get("new_exps", [])
            updated_exps = report.get("updated_exps", [])
            
            if not new_exps and not updated_exps:
                self.after(0, self.log, "Nessuna novità: il database era già aggiornato.", "system")
                self.after(0, lambda: messagebox.showinfo("Database", "Nessuna novità: il database era già aggiornato."))
            else:
                msg_lines = []
                if new_exps:
                    self.after(0, self.log, f"📦 Trovate {len(new_exps)} nuove espansioni!", "deal")
                    msg_lines.append(f"📦 {len(new_exps)} Nuove espansioni trovate:")
                    for e in new_exps:
                        self.after(0, self.log, f"  → {e['name']} ({e['count']} carte)", "info")
                        msg_lines.append(f"  - {e['name']} ({e['count']} carte)")
                
                if updated_exps:
                    self.after(0, self.log, f"🔄 Aggiornate {len(updated_exps)} espansioni esistenti!", "deal")
                    msg_lines.append(f"\n🔄 {len(updated_exps)} Espansioni aggiornate:")
                    for u in updated_exps:
                        self.after(0, self.log, f"  → {u['name']} (+{u['added_cards']} carte)", "info")
                        msg_lines.append(f"  - {u['name']} (+{u['added_cards']} carte)")
                        
                full_msg = "\n".join(msg_lines)
                self.after(0, lambda: messagebox.showinfo("Resoconto Aggiornamento", full_msg))
                
            self.after(0, self._update_last_catalog_label)
        except Exception as e:
            self.after(0, self.log, f"❌ Errore aggiornamento database: {e}", "error")
            self.after(0, lambda: messagebox.showerror("Errore", f"Aggiornamento database fallito:\n{e}"))
        finally:
            loop.close()
            self.after(0, lambda: self.btn_check_expansions.config(state=tk.NORMAL))

    def _update_last_catalog_label(self):
        last_sync = db_manager.get_last_catalog_sync()
        if last_sync:
            from datetime import datetime
            dt = last_sync if isinstance(last_sync, datetime) else datetime.fromtimestamp(last_sync.timestamp())
            self.lbl_last_catalog.config(text=f"Ultimo Agg. Database: {dt.strftime('%d/%m %H:%M:%S')}")

    # ===================================================================
    # SETTINGS
    # ===================================================================
    def load_settings(self):
        threading.Thread(target=self._fetch_settings, daemon=True).start()

    def _fetch_settings(self):
        settings = db_manager.get_crawler_settings()
        self.after(0, self._update_settings_ui, settings)
        self.after(0, self._update_last_catalog_label)

    def _update_settings_ui(self, s):
        def _set(entry, val):
            entry.delete(0, tk.END)
            entry.insert(0, str(val))

        _set(self.entry_cycle_pause, s.get("cycle_pause_hours", 6))
        _set(self.entry_exp_pause, s.get("expansion_pause_seconds", 2))
        _set(self.entry_write_limit, s.get("quota_write_limit", 18000))
        _set(self.entry_read_limit, s.get("quota_read_limit", 48000))
        self.var_verbose.set(s.get("is_verbose", True))
        self.combo_mode.set(s.get("execution_mode", "continuous"))
        _set(self.entry_sync_time, s.get("daily_sync_time", "03:00"))
        _set(self.entry_gap_pct, s.get("min_gap_pct", 150))
        _set(self.entry_gap_euro, s.get("min_gap_euro", 100))
        self.var_use_visibility.set(s.get("use_visibility_filter", True))

        # Filtri Globali
        filters = s.get("global_filters", {})
        active_langs = filters.get("languages", ["en", "it", "jp", "fr"])
        available_langs = s.get("available_languages", ["en", "jp", "zh-CN", "kr", "fr", "it"])
        
        # Costruzione dinamica lingue
        for widget in self.lang_row.winfo_children():
            widget.destroy()
        self.lang_vars.clear()
        
        for lang in available_langs:
            var = tk.BooleanVar(value=(lang in active_langs))
            self.lang_vars[lang] = var
            ttk.Checkbutton(self.lang_row, text=lang.upper(), variable=var).pack(side=tk.LEFT, padx=8)

        _set(self.entry_price_min, filters.get("min_price", 1.0))
        _set(self.entry_price_max, filters.get("max_price", 9999.0))

        # Nuovi Campi Sniper
        self.var_only_zero.set(s.get("only_zero", False))
        self.var_exclude_graded.set(s.get("exclude_graded", False))
        _set(self.entry_shipping_t1, s.get("shipping_tier1", 3.60))
        _set(self.entry_shipping_t2, s.get("shipping_tier2", 7.90))
        _set(self.entry_shipping_t3, s.get("shipping_tier3", 16.60))
        # (Già impostato sopra)
        _set(self.entry_gap_euro, s.get("min_gap_euro", 100))
        self.var_use_visibility.set(s.get("use_visibility_filter", True))

        self.log("Impostazioni caricate da Firestore.", "info")

    def save_settings(self):
        try:
            st = self.entry_sync_time.get()
            if not re.match(r"^\d{2}:\d{2}$", st):
                raise ValueError("Formato ora non valido. Usa HH:MM")

            # Costruisci lista lingue
            langs = [lang for lang, var in self.lang_vars.items() if var.get()]

            settings = {
                "cycle_pause_hours": int(self.entry_cycle_pause.get()),
                "expansion_pause_seconds": int(self.entry_exp_pause.get()),
                "quota_write_limit": int(self.entry_write_limit.get()),
                "quota_read_limit": int(self.entry_read_limit.get()),
                "is_verbose": self.var_verbose.get(),
                "execution_mode": self.combo_mode.get(),
                "daily_sync_time": st,
                "min_gap_pct": int(self.entry_gap_pct.get()),
                "min_gap_euro": int(self.entry_gap_euro.get()),
                "use_visibility_filter": self.var_use_visibility.get(),
                "only_zero": self.var_only_zero.get(),
                "exclude_graded": self.var_exclude_graded.get(),
                "shipping_tier1": float(self.entry_shipping_t1.get()),
                "shipping_tier2": float(self.entry_shipping_t2.get()),
                "shipping_tier3": float(self.entry_shipping_t3.get()),
                "global_filters": {
                    "languages": langs,
                    "min_price": float(self.entry_price_min.get()),
                    "max_price": float(self.entry_price_max.get())
                }
            }
            threading.Thread(target=db_manager.set_crawler_settings, args=(settings,), daemon=True).start()
            self.log("💾 Configurazione salvata su Firebase!", "info")
        except ValueError as e:
            messagebox.showerror("Errore", f"Verifica i campi: {e}")

    # ===================================================================
    # SCANSIONE DIRETTA (MANUALE)
    # ===================================================================
    def trigger_manual_run(self):
        """Avvia una scansione diretta dalla console, con log dettagliato."""
        self.log("⚡ Avvio scansione manuale DIRETTA...", "scan")
        self.btn_force_run.config(state=tk.DISABLED)
        threading.Thread(target=self._run_direct_scan, daemon=True).start()

    def _build_filters_from_ui(self):
        """Costruisce il dizionario filtri leggendo i valori dalla UI."""
        # Lingue
        langs = [lang for lang, var in self.lang_vars.items() if var.get()]

        try:
            gap_pct = int(self.entry_gap_pct.get())
            gap_euro = int(self.entry_gap_euro.get())
            price_min = float(self.entry_price_min.get())
            price_max = float(self.entry_price_max.get())
            ship_t1 = float(self.entry_shipping_t1.get())
            ship_t2 = float(self.entry_shipping_t2.get())
            ship_t3 = float(self.entry_shipping_t3.get())
        except ValueError:
            gap_pct, gap_euro = 300, 100
            price_min, price_max = 1.0, 9999.0
            ship_t1, ship_t2, ship_t3 = 3.60, 7.90, 16.60

        return {
            "languages": langs,
            "rarities": [],             # tutte le rarità
            "min_price": price_min,
            "max_price": price_max,
            "min_diff": 2.0,
            "min_diff_pct": 25.0,
            "only_zero": self.var_only_zero.get(),
            "exclude_graded": self.var_exclude_graded.get(),
            "gap_pct": gap_pct,
            "gap_euro": gap_euro,
            "shipping_tier1": ship_t1,
            "shipping_tier2": ship_t2,
            "shipping_tier3": ship_t3
        }

    def _run_direct_scan(self):
        """Esegue la scansione in un thread separato con logging dettagliato."""
        from engine_async import run_scan_for_expansion
        from telegram_utils import notifier

        filters = self._build_filters_from_ui()
        use_visibility = self.var_use_visibility.get()
        gap_pct_threshold = filters["gap_pct"] / 100 + 1   # es. 300% -> ratio 4.0
        gap_euro_threshold = filters["gap_euro"]

        self.after(0, self.log,
            f"📋 Filtri: Zero={filters['only_zero']}, "
            f"Sped.=[{filters['shipping_tier1']}€/{filters['shipping_tier2']}€/{filters['shipping_tier3']}€], "
            f"Lingue={filters['languages']}, Prezzo=[{filters['min_price']}-{filters['max_price']}€], "
            f"Gap≥{filters['gap_pct']}% o ≥{filters['gap_euro']}€", "info")

        # Carica espansioni visibili
        try:
            game_id = int(self.entry_game_id.get())
            expansions = db_manager.get_active_expansions(game_id, only_visible=use_visibility)
            if not expansions:
                msg = "Nessuna espansione VISIBILE trovata! Controlla la Console Test." if use_visibility \
                      else "Nessuna espansione SINCRONIZZATA trovata su Firestore. Esegui 'Aggiorna Database' nella Console Test?"
                self.after(0, self.log, f"❌ {msg}", "error")
                self.after(0, lambda: self.btn_force_run.config(state=tk.NORMAL))
                return
        except Exception as e:
            self.after(0, self.log, f"❌ Errore caricamento espansioni: {e}", "error")
            self.after(0, lambda: self.btn_force_run.config(state=tk.NORMAL))
            return

        self.after(0, self.log, f"🗂️ Trovate {len(expansions)} espansioni da scansionare.", "info")

        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)

        total_deals_found = 0
        total_alerts_sent = 0

        try:
            for i, exp in enumerate(expansions):
                exp_name = exp.get("name", f"ID:{exp['id']}")
                display_text = f"Scanning: {exp_name}"
                self.after(0, lambda t=f"Sniper Bot — {display_text}": self.title(t))
                self.after(0, lambda n=exp_name: self.lbl_current_task.config(text=display_text, foreground="#FFA726"))
                self.after(0, self.log,
                    f"🔍 [{i+1}/{len(expansions)}] Scansione: {exp_name}...", "scan")

                try:
                    deals = loop.run_until_complete(
                        run_scan_for_expansion(exp["id"], filters=filters)
                    )
                except Exception as e:
                    self.after(0, self.log, f"❌ Errore in {exp_name}: {e}", "error")
                    continue

                if not deals:
                    self.after(0, self.log,
                        f"   ↳ {exp_name}: 0 deal trovati (pre-filtro soglie).", "system")
                    continue

                self.after(0, self.log,
                    f"   ↳ {exp_name}: {len(deals)} deal trovati. Applico soglie...", "info")
                total_deals_found += len(deals)

                # Applica le soglie Sniper (Gap % o Gap €)
                for deal in deals:
                    p1 = deal["price1"]
                    p2 = deal.get("price2", p1)
                    if p1 <= 0:
                        continue

                    ratio = p2 / p1
                    diff_abs = p2 - p1

                    if ratio >= gap_pct_threshold or diff_abs >= gap_euro_threshold:
                        name = deal.get("card_name", "?")
                        lang = deal.get("language", "?").upper()
                        pct_display = round((ratio - 1) * 100, 1)

                        self.after(0, self.log,
                            f"   🎯 DEAL! {name} [{lang}] — {p1}€ → {p2}€ "
                            f"(+{pct_display}%, +{round(diff_abs,2)}€)", "deal")

                        # Invia notifica Telegram
                        alert_data = {
                            "name": name,
                            "p1": p1,
                            "p2": p2,
                            "diff_pct": pct_display,
                            "diff_abs": round(diff_abs, 2),
                            "url": deal.get("url", ""),
                            "img_url": deal.get("image_url", ""),
                            "language": deal.get("language", "??"),
                            "card_number": deal.get("card_number", "")
                        }
                        try:
                            success = loop.run_until_complete(notifier.send_card_alert(alert_data))
                            if success:
                                total_alerts_sent += 1
                            else:
                                self.after(0, self.log, f"   ⚠️ Telegram ha rifiutato l'invio per {name}", "error")
                        except Exception as tg_err:
                            self.after(0, self.log, f"   ❌ Errore Telegram: {tg_err}", "error")
            
            self.after(0, lambda: self.lbl_current_task.config(text="PRONTO", foreground="#A6E3A1"))
        except Exception as e:
            self.after(0, self.log, f"❌ Errore generale scansione: {e}", "error")

        finally:
            loop.close()

        self.after(0, self.log,
            f"✅ SCANSIONE COMPLETATA — {total_deals_found} deal trovati, "
            f"{total_alerts_sent} alert inviati su Telegram.", "deal")
        self.after(0, lambda: self.btn_force_run.config(state=tk.NORMAL))

    def open_telegram_console(self):
        from telegram_console import TelegramConsole
        tg = TelegramConsole(self)
        tg.grab_set()  # Focus sulla finestra
        self.log("📢 Console Telegram Bot aperta.", "info")

    def test_telegram(self):
        from telegram_utils import notifier
        self.log("✈️ Invio test Telegram...", "scan")

        def run_tg_test():
            success = asyncio.run(notifier.send_message("🚀 *Test Admin Console*: Va tutto bene!"))
            if success:
                self.after(0, self.log, "✅ Messaggio Telegram inviato!", "deal")
            else:
                self.after(0, self.log, "❌ Errore invio Telegram.", "error")

        threading.Thread(target=run_tg_test, daemon=True).start()


if __name__ == "__main__":
    app = AdminConsole()
    app.mainloop()
