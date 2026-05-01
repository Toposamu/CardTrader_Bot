import tkinter as tk
from tkinter import ttk, messagebox
import threading
import asyncio
import time
import re
import sys
import webbrowser
import httpx
import os
import json
from datetime import datetime
from io import BytesIO
from PIL import Image, ImageTk

# Import moduli bot
import db_manager
from engine_async import run_scan_for_expansion, fetch_expansion_products, analyze_products, fetch_blueprints_for_expansion
from catalog_sync import check_new_expansions, sync_expansion_cards
from telegram_utils import notifier

# Colori per i log
COLORS = {
    "info": "#4FC3F7", "deal": "#66BB6A", "scan": "#FFA726",
    "error": "#EF5350", "wait": "#AB47BC", "system": "#B0BEC5",
}

class MasterDashboard(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title("CardTrader Sniper — Master Dashboard")
        self.geometry("1400x900")
        self.minsize(1100, 700)
        self.configure(bg="#1E1E2E")
        
        # Variabili di stato globali
        self.server_is_running = False
        self.tg_bot_is_running = False
        self.active_section = None
        
        self._setup_styles()
        self._build_layout()
        
        # Inizializza sulla prima sezione
        self.show_section("dashboard")
        
        self.log("Master Dashboard inizializzata.", "system")

    def _setup_styles(self):
        style = ttk.Style(self)
        style.theme_use("clam")

        # Stile base Catppuccin Mocha
        style.configure(".", background="#1E1E2E", foreground="#FFFFFF", font=("Segoe UI", 10))
        
        # LabelFrames
        style.configure("TLabelframe", background="#1E1E2E", foreground="#89B4FA", font=("Segoe UI", 10, "bold"))
        style.configure("TLabelframe.Label", background="#1E1E2E", foreground="#89B4FA")
        
        # Entry (Contrasto stile terminale)
        style.configure("TEntry", fieldbackground="#000000", foreground="#00FF00", 
                        insertcolor="#FFFFFF", bordercolor="#89B4FA", padding=5)
        
        # Testi specifici
        style.configure("Title.TLabel", font=("Segoe UI", 14, "bold"), foreground="#F9E2AF", background="#1E1E2E")
        style.configure("Status.TLabel", font=("Segoe UI", 12, "bold"), foreground="#A6E3A1", background="#1E1E2E")
        style.configure("Small.TLabel", font=("Segoe UI", 9, "italic"), foreground="#BAC2DE", background="#1E1E2E")
        
        # Bottoni
        style.configure("TButton", padding=5, font=("Segoe UI", 10))
        style.configure("Accent.TButton", background="#89B4FA", foreground="#1E1E2E", font=("Segoe UI", 10, "bold"))
        style.map("Accent.TButton", background=[("active", "#74C7EC")])
        style.configure("Danger.TButton", background="#F38BA8", foreground="#1E1E2E", font=("Segoe UI", 9, "bold"))
        style.map("Danger.TButton", background=[("active", "#EF5350")])
        
        # Sidebar Menu Buttons
        style.configure("Menu.TButton", background="#181825", foreground="#CDD6F4", borderwidth=0, font=("Segoe UI", 11))
        style.map("Menu.TButton", background=[("active", "#313244")], foreground=[("active", "#FFFFFF")])

    def _build_layout(self):
        """Costruisce il layout principale: Sidebar a sinistra, Contenuto a destra"""
        
        # --- SIDEBAR (Left) ---
        self.sidebar = tk.Frame(self, bg="#181825", width=200)
        self.sidebar.pack(side=tk.LEFT, fill=tk.Y)
        self.sidebar.pack_propagate(False) # Mantieni larghezza fissa
        
        # Logo/Titolo Sidebar
        tk.Label(self.sidebar, text="CT SNIPER", font=("Segoe UI", 18, "bold"), 
                 bg="#181825", fg="#89B4FA", pady=20).pack(fill=tk.X)
                 
        # Bottoni Navigazione
        self.btn_nav_dash = ttk.Button(self.sidebar, text="🏠 Dashboard", style="Menu.TButton", 
                                       command=lambda: self.show_section("dashboard"))
        self.btn_nav_dash.pack(fill=tk.X, pady=5, padx=10)
        
        self.btn_nav_cat = ttk.Button(self.sidebar, text="🗂 Catalogo", style="Menu.TButton",
                                      command=lambda: self.show_section("catalogo"))
        self.btn_nav_cat.pack(fill=tk.X, pady=5, padx=10)
        
        self.btn_nav_search = ttk.Button(self.sidebar, text="🔍 Ricerca", style="Menu.TButton",
                                         command=lambda: self.show_section("ricerca"))
        self.btn_nav_search.pack(fill=tk.X, pady=5, padx=10)
        
        self.btn_nav_tg = ttk.Button(self.sidebar, text="📢 Telegram Bot", style="Menu.TButton",
                                     command=lambda: self.show_section("telegram"))
        self.btn_nav_tg.pack(fill=tk.X, pady=5, padx=10)

        # Separatore visivo prima della console globale
        tk.Frame(self.sidebar, bg="#45475A", height=1).pack(fill=tk.X, pady=20, padx=10)
        
        # --- GLOBAL LOG CONSOLE (Bottom Left) ---
        tk.Label(self.sidebar, text="System Log", bg="#181825", fg="#BAC2DE", font=("Segoe UI", 9)).pack(anchor=tk.W, padx=10)
        self.log_text = tk.Text(self.sidebar, bg="#11111B", fg="#CDD6F4", font=("Consolas", 8),
                                state="disabled", wrap=tk.WORD, relief=tk.FLAT, height=15)
        self.log_text.pack(fill=tk.BOTH, expand=True, padx=5, pady=(0, 10))
        for tag, color in COLORS.items():
            self.log_text.tag_configure(tag, foreground=color)
        self.log_text.tag_configure("timestamp", foreground="#585B70")

        # --- MAIN CONTENT AREA (Right) ---
        self.main_area = tk.Frame(self, bg="#1E1E2E")
        self.main_area.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        
        # Dizionario per memorizzare i frame delle sezioni
        self.sections = {}
        
        # Inizializza i container per ogni sezione
        self._init_dashboard_section()
        self._init_catalogo_section()
        self._init_ricerca_section()
        self._init_telegram_section()

    def show_section(self, section_name):
        """Nasconde la sezione corrente e mostra quella richiesta."""
        if self.active_section == section_name:
            return
            
        # Nascondi tutte
        for name, frame in self.sections.items():
            frame.pack_forget()
            
        # Mostra la richiesta
        if section_name in self.sections:
            self.sections[section_name].pack(fill=tk.BOTH, expand=True)
            self.active_section = section_name
            self.log(f"Navigato verso: {section_name}", "info")
            
        # Highlight bottone attivo (Semplice)
        buttons = {
            "dashboard": self.btn_nav_dash, "catalogo": self.btn_nav_cat,
            "ricerca": self.btn_nav_search, "telegram": self.btn_nav_tg
        }
        for name, btn in buttons.items():
            if name == section_name:
                btn.config(text=f"▶ {btn['text'].replace('▶ ', '')}")
            else:
                btn.config(text=btn['text'].replace("▶ ", ""))

    # --- LOGGING GLOBALE ---
    def log(self, message, log_type="system"):
        ts = datetime.now().strftime("%H:%M:%S")
        self.log_text.config(state="normal")
        self.log_text.insert(tk.END, f"[{ts}] ", "timestamp")
        self.log_text.insert(tk.END, message + "\n", log_type)
        self.log_text.see(tk.END)
        self.log_text.config(state="disabled")

    # ==========================================
    # PLACEHOLDER SEZIONI (da riempire dopo)
    # ==========================================
    def _init_dashboard_section(self):
        frame = tk.Frame(self.main_area, bg="#1E1E2E")
        self.sections["dashboard"] = frame
        
        # Canvas per scorrimento
        canvas = tk.Canvas(frame, bg="#1E1E2E", highlightthickness=0)
        scrollbar = ttk.Scrollbar(frame, orient=tk.VERTICAL, command=canvas.yview)
        scroll_frame = ttk.Frame(canvas)
        
        scroll_frame.bind("<Configure>", lambda e: canvas.configure(scrollregion=canvas.bbox("all")))
        canvas.create_window((0, 0), window=scroll_frame, anchor="nw")
        canvas.configure(yscrollcommand=scrollbar.set)
        
        canvas.pack(side=tk.LEFT, fill=tk.BOTH, expand=True, padx=10, pady=10)
        scrollbar.pack(side=tk.RIGHT, fill=tk.Y)
        canvas.bind_all("<MouseWheel>", lambda e: canvas.yview_scroll(int(-1*(e.delta/120)), "units"))

        ttk.Label(scroll_frame, text="⚡ Pannello di Controllo Principale", style="Title.TLabel").pack(pady=(10, 20), anchor=tk.W)

        # ----- Stato Server (Master Switch) -----
        f_status = ttk.LabelFrame(scroll_frame, text="Stato Crawler Server (GitHub Action)", padding=15)
        f_status.pack(fill=tk.X, pady=10)

        row_status = ttk.Frame(f_status)
        row_status.pack(fill=tk.X)
        self.lbl_server_status = ttk.Label(row_status, text="Stato: In caricamento...", style="Status.TLabel")
        self.lbl_server_status.pack(side=tk.LEFT, padx=5)
        self.btn_toggle_server = ttk.Button(row_status, text="...", command=self.toggle_server, style="Accent.TButton")
        self.btn_toggle_server.pack(side=tk.RIGHT, padx=5)
        
        ttk.Button(row_status, text="🚀 AVVIA ORA (REMOTO)", command=self.force_remote_scan).pack(side=tk.RIGHT, padx=5)

        row_info = ttk.Frame(f_status)
        row_info.pack(fill=tk.X, pady=(10, 0))
        self.lbl_last_run = ttk.Label(row_info, text="Ultimo Controllo: ---", style="Small.TLabel")
        self.lbl_last_run.pack(side=tk.LEFT, padx=5)
        self.lbl_live_status = ttk.Label(row_info, text="⏸ In attesa...", style="Small.TLabel")
        self.lbl_live_status.pack(side=tk.RIGHT, padx=5)

        # ----- Quota Firebase -----
        f_quota = ttk.LabelFrame(scroll_frame, text="Utilizzo Quota Firebase", padding=15)
        f_quota.pack(fill=tk.X, pady=10)

        row_q = ttk.Frame(f_quota)
        row_q.pack(fill=tk.X)
        self.lbl_reads = ttk.Label(row_q, text="Letture: ...")
        self.lbl_reads.pack(side=tk.LEFT, padx=5)
        self.lbl_writes = ttk.Label(row_q, text="Scritture: ...")
        self.lbl_writes.pack(side=tk.LEFT, padx=30)
        ttk.Button(row_q, text="🔄 Aggiorna Quota", command=self.refresh_quota).pack(side=tk.RIGHT, padx=5)

        # Avvio automatismi dashboard
        self.after(500, self.status_refresh_loop)
        self.after(800, self.refresh_quota)
        self.after(1000, self._start_log_listener)

    # ==========================================
    # LOGICA DASHBOARD
    # ==========================================
    def status_refresh_loop(self):
        threading.Thread(target=self._refresh_status_thread, daemon=True).start()
        self.after(30000, self.status_refresh_loop)

    def _refresh_status_thread(self):
        status = db_manager.get_server_status()
        self.after(0, self._update_status_ui, status)

    def _update_status_ui(self, is_running):
        self.server_is_running = is_running
        if is_running:
            self.lbl_server_status.config(text="● ONLINE (Attivo su GitHub)", foreground="#A6E3A1")
            self.btn_toggle_server.config(text="SPEGNI CRAWLER", style="Danger.TButton")
        else:
            self.lbl_server_status.config(text="● OFFLINE", foreground="#F38BA8")
            self.btn_toggle_server.config(text="ACCENDI CRAWLER", style="Accent.TButton")

    def toggle_server(self):
        new_status = not self.server_is_running
        self.log(f"Impostazione Master Switch: {'ON' if new_status else 'OFF'}...", "system")
        threading.Thread(target=self._set_status_thread, args=(new_status,), daemon=True).start()

    def _set_status_thread(self, status):
        db_manager.set_server_status(status)
        self.after(0, self._update_status_ui, status)
        msg = f"Master Switch {'AVVIATO ✅' if status else 'FERMATO 🛑'}"
        self.after(0, self.log, msg, "info")

    def force_remote_scan(self):
        if not messagebox.askyesno("Conferma", "Vuoi forzare un ciclo di scansione immediato su GitHub?\n(Il crawler partirà entro 1-2 minuti se è acceso)"):
            return
        
        self.log("Invio comando di scansione remota...", "system")
        threading.Thread(target=self._run_force_remote_thread, daemon=True).start()

    def _run_force_remote_thread(self):
        try:
            db_manager.db.collection("system").document("crawler_settings").update({"force_run_trigger": True})
            self.after(0, self.log, "🚀 Comando inviato! Il crawler remoto si attiverà a breve.", "deal")
        except Exception as e:
            self.after(0, self.log, f"❌ Errore invio comando: {e}", "error")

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
        self.lbl_reads.config(text=f"Letture: {r}/50.000", foreground=r_color)
        self.lbl_writes.config(text=f"Scritture: {w}/20.000", foreground=w_color)

    def _start_log_listener(self):
        def on_status_change(doc_snapshot, changes, read_time):
            if not doc_snapshot: return
            data = doc_snapshot[0].to_dict()
            msg = data.get("current_msg", "")
            status = data.get("current_status", "idle")
            icon = "🟢" if status == "running" else "⏸ " if status == "idle" else "⚪"
            lr = data.get("last_run")
            
            def update_ui():
                self.lbl_live_status.config(text=f"{icon} {msg}" if msg else f"{icon} In attesa...")
                if lr:
                    dt = lr if isinstance(lr, datetime) else datetime.fromtimestamp(lr.timestamp())
                    self.lbl_last_run.config(text=f"Ultimo: {dt.strftime('%d/%m %H:%M:%S')}")
                if msg and hasattr(self, '_last_live_msg') and msg != self._last_live_msg:
                    log_type = "scan" if "Scansione" in msg else ("deal" if "SNIPER" in msg else "info")
                    self.log(msg, log_type)
                self._last_live_msg = msg
            self.after(0, update_ui)

        self._last_live_msg = ""
        try:
            db_manager.status_ref.on_snapshot(on_status_change)
            self.log("Listener Firebase Real-Time attivato.", "info")
        except Exception as e:
            self.log(f"Errore listener: {e}", "error")

    def _init_catalogo_section(self):
        frame = tk.Frame(self.main_area, bg="#1E1E2E")
        self.sections["catalogo"] = frame
        
        ttk.Label(frame, text="🗂 Gestione Catalogo ed Espansioni", style="Title.TLabel").pack(pady=20, padx=20, anchor=tk.W)

        # ----- Azioni Globali -----
        f_actions = ttk.LabelFrame(frame, text="Azioni Globali Catalogo", padding=15)
        f_actions.pack(fill=tk.X, padx=20, pady=5)
        
        row_cat = ttk.Frame(f_actions)
        row_cat.pack(fill=tk.X)
        ttk.Label(row_cat, text="ID Gioco:").pack(side=tk.LEFT, padx=5)
        self.entry_game_id = ttk.Entry(row_cat, width=5)
        self.entry_game_id.insert(0, "15")
        self.entry_game_id.pack(side=tk.LEFT, padx=3)
        self.btn_check_expansions = ttk.Button(row_cat, text="Aggiorna Database Catalogo (Nuove Espansioni)", command=self.check_expansions)
        self.btn_check_expansions.pack(side=tk.LEFT, padx=10)
        self.btn_sync_db = ttk.Button(row_cat, text="Aggiorna Carte Mancanti (Sync)", command=self.sync_db_cards)
        self.btn_sync_db.pack(side=tk.RIGHT, padx=5)

        # ----- Lista Espansioni -----
        f_exp = ttk.LabelFrame(frame, text="Espansioni (Tasto dx: Escludi/Includi)", padding=15)
        f_exp.pack(fill=tk.BOTH, expand=True, padx=20, pady=10)
        
        self.exp_tree = ttk.Treeview(f_exp, columns=("name",), show='tree')
        exp_scroll = ttk.Scrollbar(f_exp, orient=tk.VERTICAL, command=self.exp_tree.yview)
        self.exp_tree.configure(yscroll=exp_scroll.set)
        exp_scroll.pack(side=tk.RIGHT, fill=tk.Y)
        self.exp_tree.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        
        self.exp_tree.tag_configure("excluded", foreground="#585B70") # Grigio scuro per escluse
        self.exp_tree.tag_configure("active", foreground="#A6E3A1")   # Verde per attive
        
        self.exp_tree.bind("<Button-3>", self.toggle_exclude_expansion)
        
        self.all_expansions = []
        self.excluded_expansions = set()
        
        # Caricamento configurazione locale per le esclusioni
        self.config_file = "config.json"
        self._load_local_config()
        
        self.after(1500, self.load_expansions_startup_thread)
        self.after(500, self.fetch_languages_thread)

    # ==========================================
    # LOGICA LINGUE E CATALOGO
    # ==========================================
    def fetch_languages_thread(self):
        threading.Thread(target=self._run_fetch_languages, daemon=True).start()

    def _run_fetch_languages(self):
        try:
            game_id = int(self.entry_game_id.get())
        except:
            game_id = 15
        try:
            url = f"https://api.cardtrader.com/api/v2/categories?game_id={game_id}"
            headers = {"Authorization": f"Bearer {os.getenv('CARDTRADER_API_KEY')}"}
            resp = httpx.get(url, headers=headers, timeout=10.0)
            resp.raise_for_status()
            cats = resp.json()
            
            lang_list = []
            for c in cats:
                if 'Single Card' in c.get('name', '') or c.get('id') == 192:
                    for p in c.get('properties', []):
                        if 'language' in p.get('name', '').lower():
                            lang_list = p.get('possible_values', [])
                            break
                    if lang_list:
                        break
            
            if not lang_list:
                lang_list = ['en', 'jp'] # Fallback
                
            self.after(0, self._render_languages, lang_list)
        except Exception as e:
            self.after(0, self.log, f"Errore fetch lingue: {e}", "error")

    def _render_languages(self, lang_list):
        # Pulisci i frame
        for widget in self.search_lang_frame.winfo_children():
            widget.destroy()
        for widget in self.tg_lang_frame.winfo_children():
            widget.destroy()
            
        self.search_lang_vars = {}
        self.tg_lang_vars = {}
        
        # Rigenera Ricerca
        saved_langs = self.config_data.get("langs", ['en', 'jp'])
        for lang in lang_list:
            var = tk.BooleanVar(value=(lang in saved_langs))
            self.search_lang_vars[lang] = var
            ttk.Checkbutton(self.search_lang_frame, text=lang.upper(), variable=var).pack(side=tk.LEFT, padx=3)
            
        # Rigenera Telegram
        for lang in lang_list:
            var = tk.BooleanVar(value=True) # poi tg_load_settings sovrascriverà se esiste
            self.tg_lang_vars[lang] = var
            ttk.Checkbutton(self.tg_lang_frame, text=lang.upper(), variable=var).pack(side=tk.LEFT, padx=5)
            
        # Se Telegram ha già scaricato i settings, ri-applichiamoli alle nuove vars
        if hasattr(self, '_last_tg_cfg'):
            self._apply_tg_settings(self._last_tg_cfg)

    # ==========================================
    # LOGICA CATALOGO
    # ==========================================
    def _load_local_config(self):
        try:
            if os.path.exists(self.config_file):
                with open(self.config_file, "r") as f:
                    data = json.load(f)
                    self.excluded_expansions = set(data.get("excluded_expansions", []))
        except:
            self.excluded_expansions = set()

    def _save_local_config(self, key, value):
        try:
            data = {}
            if os.path.exists(self.config_file):
                with open(self.config_file, "r") as f:
                    data = json.load(f)
            data[key] = value
            with open(self.config_file, "w") as f:
                json.dump(data, f, indent=4)
        except Exception as e:
            self.log(f"Errore salvataggio config: {e}", "error")

    def format_expansion_name(self, name):
        match = re.match(r"^([A-Za-z]+)-?([0-9A-Za-z]+):\s*(.*)", name)
        if match:
            return f"{match.group(1).upper()}{match.group(2)} - {match.group(3)}"
        return name

    def load_expansions_startup_thread(self):
        self.exp_tree.insert('', tk.END, text="Sincronizzazione catalogo dal server in corso...")
        threading.Thread(target=self._run_startup_sync, daemon=True).start()

    def _run_startup_sync(self):
        try:
            game_id = int(self.entry_game_id.get())
        except ValueError:
            game_id = 15
        synced_ids = db_manager.get_synced_expansion_ids(game_id)
        all_exps, new_exps = check_new_expansions(game_id, synced_ids)
        
        if not all_exps:
            self.after(0, lambda: self.exp_tree.insert('', tk.END, text="Errore nel caricamento espansioni!"))
            return
            
        for e in all_exps:
            e["name"] = self.format_expansion_name(e.get("name", "Sconosciuta"))
            
        self.all_expansions = all_exps
        self.after(0, self._render_expansions)
        
        if new_exps:
            exp_ids = [e["id"] for e in new_exps]
            self.after(0, lambda: self.btn_sync_db.config(state=tk.DISABLED, text=f"Auto-Sync di {len(new_exps)} nuove espansioni..."))
            self._run_sync_db_cards(game_id, exp_ids, background=True)

    def _render_expansions(self):
        for item in self.exp_tree.get_children():
            self.exp_tree.delete(item)
            
        active_list = [e for e in self.all_expansions if e["id"] not in self.excluded_expansions]
        excluded_list = [e for e in self.all_expansions if e["id"] in self.excluded_expansions]
        
        active_list.sort(key=lambda x: x["name"])
        excluded_list.sort(key=lambda x: x["name"])
        
        for e in active_list:
            self.exp_tree.insert('', tk.END, iid=str(e["id"]), text=e["name"], tags=("active",))
        for e in excluded_list:
            self.exp_tree.insert('', tk.END, iid=str(e["id"]), text=e["name"], tags=("excluded",))
            
        if hasattr(self, 'search_exp_listbox'):
            self.refresh_search_expansions_list()

    def toggle_exclude_expansion(self, event):
        item_id = self.exp_tree.identify_row(event.y)
        if not item_id: return
        item_id_int = int(item_id)
        
        is_hidden = item_id_int not in self.excluded_expansions
        if is_hidden:
            self.excluded_expansions.add(item_id_int)
        else:
            self.excluded_expansions.remove(item_id_int)
            
        try:
            game_id = int(self.entry_game_id.get())
        except ValueError:
            game_id = 15
            
        threading.Thread(target=db_manager.set_expansion_visibility, args=(game_id, item_id_int, is_hidden), daemon=True).start()
        self._save_local_config("excluded_expansions", list(self.excluded_expansions))
        self._render_expansions()
        self.log(f"Espansione {item_id_int} impostata come {'Nascosta' if is_hidden else 'Visibile'}.", "info")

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
            new_exps = report.get("new_exps", [])
            updated_exps = report.get("updated_exps", [])
            
            if not new_exps and not updated_exps:
                self.after(0, self.log, "Nessuna novità: il database era già aggiornato.", "system")
            else:
                if new_exps:
                    self.after(0, self.log, f"📦 Trovate {len(new_exps)} nuove espansioni!", "deal")
                if updated_exps:
                    self.after(0, self.log, f"🔄 Aggiornate {len(updated_exps)} espansioni esistenti!", "deal")
                    
            # Ricarica lista visiva
            self.after(0, self.load_expansions_startup_thread)
        except Exception as e:
            self.after(0, self.log, f"❌ Errore aggiornamento database: {e}", "error")
        finally:
            loop.close()
            self.after(0, lambda: self.btn_check_expansions.config(state=tk.NORMAL))

    def sync_db_cards(self):
        self.btn_sync_db.config(state=tk.DISABLED, text="Sincronizzazione in corso...")
        threading.Thread(target=self._run_full_sync_thread, daemon=True).start()

    def _run_full_sync_thread(self):
        try:
            game_id = int(self.entry_game_id.get())
        except ValueError:
            game_id = 15
        try:
            synced_ids = db_manager.get_synced_expansion_ids(game_id)
            all_exps, new_exps = check_new_expansions(game_id, synced_ids)
            
            if not new_exps:
                self.after(0, self.log, "Il database è già sincronizzato con le API.", "info")
                self.after(0, lambda: self.btn_sync_db.config(state=tk.NORMAL, text="Aggiorna Carte Mancanti (Sync)"))
                return
            
            for e in all_exps:
                e["name"] = self.format_expansion_name(e.get("name", "Sconosciuta"))
            self.all_expansions = all_exps
            self.after(0, self._render_expansions)
            
            exp_ids_to_sync = [e["id"] for e in new_exps]
            self.after(0, lambda: self.btn_sync_db.config(text=f"Sync di {len(exp_ids_to_sync)} espansioni..."))
            self._run_sync_db_cards(game_id, exp_ids_to_sync)
        except Exception as e:
            self.after(0, self.log, f"Sincronizzazione fallita: {e}", "error")
            self.after(0, lambda: self.btn_sync_db.config(state=tk.NORMAL, text="Aggiorna Carte Mancanti (Sync)"))

    def _run_sync_db_cards(self, game_id, exp_ids, background=False):
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)
        try:
            for exp_id in exp_ids:
                loop.run_until_complete(sync_expansion_cards(game_id, exp_id))
            if not background:
                self.after(0, self.log, "Catalogo carte sincronizzato con successo!", "deal")
        except Exception as e:
            self.after(0, self.log, f"Errore durante sync carte: {e}", "error")
        finally:
            loop.close()
            if not background:
                self.after(0, lambda: self.btn_sync_db.config(state=tk.NORMAL, text="Aggiorna Carte Mancanti (Sync)"))

    def _init_ricerca_section(self):
        frame = tk.Frame(self.main_area, bg="#1E1E2E")
        self.sections["ricerca"] = frame
        
        # Load config
        self.config_data = {}
        if os.path.exists(self.config_file):
            try:
                with open(self.config_file, "r") as f:
                    self.config_data = json.load(f)
            except: pass
            
        self.deals_metadata = {}
        self.current_selected_deal = None

        ttk.Label(frame, text="🔍 Ricerca Personale", style="Title.TLabel").pack(pady=10, padx=20, anchor=tk.W)

        # --- Pannello Superiore (Parametri + Espansioni) ---
        top_pane = ttk.Frame(frame)
        top_pane.pack(fill=tk.X, padx=20, pady=5)
        
        # Parametri
        param_frame = ttk.LabelFrame(top_pane, text="Parametri di Ricerca (Locali)", padding=10)
        param_frame.pack(side=tk.LEFT, fill=tk.BOTH, expand=True, padx=(0, 5))
        
        r0 = ttk.Frame(param_frame); r0.pack(fill=tk.X, pady=2)
        ttk.Label(r0, text="Prezzo Min:").pack(side=tk.LEFT, padx=2)
        self.entry_pmin = ttk.Entry(r0, width=6); self.entry_pmin.insert(0, str(self.config_data.get("pmin", 1.0))); self.entry_pmin.pack(side=tk.LEFT, padx=2)
        ttk.Label(r0, text="Prezzo Max:").pack(side=tk.LEFT, padx=10)
        self.entry_pmax = ttk.Entry(r0, width=6); self.entry_pmax.insert(0, str(self.config_data.get("pmax", 1000.0))); self.entry_pmax.pack(side=tk.LEFT, padx=2)
        ttk.Label(r0, text="Diff Min (€):").pack(side=tk.LEFT, padx=10)
        self.entry_dmin = ttk.Entry(r0, width=6); self.entry_dmin.insert(0, str(self.config_data.get("dmin", 2.0))); self.entry_dmin.pack(side=tk.LEFT, padx=2)
        ttk.Label(r0, text="Diff (%):").pack(side=tk.LEFT, padx=10)
        self.entry_dpmin = ttk.Entry(r0, width=6); self.entry_dpmin.insert(0, str(self.config_data.get("dpmin", 25.0))); self.entry_dpmin.pack(side=tk.LEFT, padx=2)

        r1 = ttk.Frame(param_frame); r1.pack(fill=tk.X, pady=2)
        ttk.Label(r1, text="Lingue:").pack(side=tk.LEFT, padx=2)
        self.search_lang_frame = ttk.Frame(r1)
        self.search_lang_frame.pack(side=tk.LEFT)
        self.search_lang_vars = {}
        ttk.Label(self.search_lang_frame, text="Caricamento...").pack(side=tk.LEFT, padx=3)
            
        self.var_zero = tk.BooleanVar(value=self.config_data.get("zero_only", False))
        ttk.Checkbutton(r1, text="Solo CT Zero", variable=self.var_zero).pack(side=tk.LEFT, padx=15)
        self.var_exc_grad = tk.BooleanVar(value=self.config_data.get("exclude_graded", False))
        ttk.Checkbutton(r1, text="No Gradate", variable=self.var_exc_grad).pack(side=tk.LEFT, padx=5)

        r2 = ttk.Frame(param_frame); r2.pack(fill=tk.X, pady=2)
        ttk.Label(r2, text="Rarità:").pack(side=tk.LEFT, padx=2)
        self.search_rarity_vars = {}
        rarities_list = ['Common', 'Uncommon', 'Rare', 'Super Rare', 'Secret Rare', 'Alternate Art', 'Promo', 'Leader', 'Special', 'DON!!']
        saved_rarities = self.config_data.get("rarities", rarities_list)
        for r in rarities_list:
            var = tk.BooleanVar(value=(r in saved_rarities))
            self.search_rarity_vars[r] = var
            ttk.Checkbutton(r2, text=r[:3], variable=var).pack(side=tk.LEFT, padx=2)

        r3 = ttk.Frame(param_frame); r3.pack(fill=tk.X, pady=2)
        ttk.Label(r3, text="Sped T1 (<20€):").pack(side=tk.LEFT, padx=2)
        self.entry_st1 = ttk.Entry(r3, width=5); self.entry_st1.insert(0, str(self.config_data.get("shipping_tier1", 3.60))); self.entry_st1.pack(side=tk.LEFT, padx=2)
        ttk.Label(r3, text="T2 (20-100€):").pack(side=tk.LEFT, padx=10)
        self.entry_st2 = ttk.Entry(r3, width=5); self.entry_st2.insert(0, str(self.config_data.get("shipping_tier2", 7.90))); self.entry_st2.pack(side=tk.LEFT, padx=2)
        ttk.Label(r3, text="T3 (>100€):").pack(side=tk.LEFT, padx=10)
        self.entry_st3 = ttk.Entry(r3, width=5); self.entry_st3.insert(0, str(self.config_data.get("shipping_tier3", 16.60))); self.entry_st3.pack(side=tk.LEFT, padx=2)

        # Espansioni
        exp_frame = ttk.LabelFrame(top_pane, text="Espansioni da Scansionare", padding=10)
        exp_frame.pack(side=tk.RIGHT, fill=tk.Y, padx=(5, 0))
        self.search_exp_listbox = tk.Listbox(exp_frame, selectmode=tk.EXTENDED, width=40, height=8, bg="#11111B", fg="#CDD6F4", relief=tk.FLAT)
        exp_list_scroll = ttk.Scrollbar(exp_frame, orient=tk.VERTICAL, command=self.search_exp_listbox.yview)
        self.search_exp_listbox.configure(yscrollcommand=exp_list_scroll.set)
        self.search_exp_listbox.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        exp_list_scroll.pack(side=tk.RIGHT, fill=tk.Y)
        
        self.btn_run_search = ttk.Button(frame, text="🚀 AVVIA RICERCA DI TEST SULLA SELEZIONE", command=self.start_test, style="Accent.TButton")
        self.btn_run_search.pack(fill=tk.X, padx=20, pady=5)

        # --- Contenitore Inferiore (Risultati + Anteprima) ---
        bottom_pane = ttk.Frame(frame)
        bottom_pane.pack(fill=tk.BOTH, expand=True, padx=20, pady=5)

        # Treeview
        tree_frame = ttk.Frame(bottom_pane)
        tree_frame.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        cols = ("blueprint", "card_name", "lang", "price1", "price2", "diff_abs", "diff_pct", "url", "coll_num")
        self.tree = ttk.Treeview(tree_frame, columns=cols, show='headings')
        
        self.tree.heading("blueprint", text="Blueprint", command=lambda: self.sort_column("blueprint", False))
        self.tree.heading("card_name", text="Nome Carta", command=lambda: self.sort_column("card_name", False))
        self.tree.heading("lang", text="Lang", command=lambda: self.sort_column("lang", False))
        self.tree.heading("price1", text="Min (€)", command=lambda: self.sort_column("price1", False))
        self.tree.heading("price2", text="2° Prezzo", command=lambda: self.sort_column("price2", False))
        self.tree.heading("diff_abs", text="Diff (€)", command=lambda: self.sort_column("diff_abs", False))
        self.tree.heading("diff_pct", text="Conv (%)", command=lambda: self.sort_column("diff_pct", False))
        
        self.tree.column("blueprint", width=80)
        self.tree.column("card_name", width=200)
        self.tree.column("lang", width=40)
        self.tree.column("price1", width=70)
        self.tree.column("price2", width=70)
        self.tree.column("diff_abs", width=70)
        self.tree.column("diff_pct", width=70)
        self.tree.column("url", width=0, stretch=tk.NO)
        self.tree.column("coll_num", width=0, stretch=tk.NO)
        
        tree_scroll = ttk.Scrollbar(tree_frame, orient=tk.VERTICAL, command=self.tree.yview)
        self.tree.configure(yscrollcommand=tree_scroll.set)
        self.tree.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        tree_scroll.pack(side=tk.RIGHT, fill=tk.Y)
        
        self.tree.bind("<Double-1>", self.on_double_click)
        self.tree.bind("<<TreeviewSelect>>", self.on_select)

        # Anteprima e Azioni
        action_frame = ttk.Frame(bottom_pane, width=250)
        action_frame.pack(side=tk.RIGHT, fill=tk.Y, padx=(10, 0))
        action_frame.pack_propagate(False)
        
        mkm_frame = ttk.LabelFrame(action_frame, text="Cardmarket", padding=5)
        mkm_frame.pack(fill=tk.X, pady=(0, 10))
        self.btn_mkm_view = ttk.Button(mkm_frame, text="Vedi su MKM", command=self.open_mkm_page, state=tk.DISABLED)
        self.btn_mkm_view.pack(fill=tk.X, pady=2)
        self.btn_mkm_price = ttk.Button(mkm_frame, text="Anteprima MKM", command=self.fetch_mkm_preview, state=tk.DISABLED)
        self.btn_mkm_price.pack(fill=tk.X, pady=2)
        self.lbl_mkm_info = ttk.Label(mkm_frame, text="", font=("Segoe UI", 9, "italic"))
        self.lbl_mkm_info.pack(pady=2)

        self.lbl_image = ttk.Label(action_frame, text="Seleziona carta", borderwidth=1, relief="groove", anchor=tk.CENTER)
        self.lbl_image.pack(fill=tk.BOTH, expand=True, pady=5)
        
        self.btn_send_tg = ttk.Button(action_frame, text="📢 PUBBLICA SU TELEGRAM", command=self.send_to_telegram, state=tk.DISABLED, style="Accent.TButton")
        self.btn_send_tg.pack(fill=tk.X, pady=5)

    # ==========================================
    # LOGICA RICERCA
    # ==========================================
    def refresh_search_expansions_list(self):
        """Chiamato dalla logica Catalogo per aggiornare la lista delle espansioni nella Ricerca."""
        self.search_exp_listbox.delete(0, tk.END)
        self.search_exp_map = {}
        
        # Mostra solo quelle attive
        active_list = [e for e in getattr(self, 'all_expansions', []) if e["id"] not in getattr(self, 'excluded_expansions', set())]
        active_list.sort(key=lambda x: x["name"])
        
        for idx, e in enumerate(active_list):
            self.search_exp_listbox.insert(tk.END, e["name"])
            self.search_exp_map[idx] = e["id"]

    def _save_search_config(self):
        try:
            self._save_local_config("pmin", float(self.entry_pmin.get()))
            self._save_local_config("pmax", float(self.entry_pmax.get()))
            self._save_local_config("dmin", float(self.entry_dmin.get()))
            self._save_local_config("dpmin", float(self.entry_dpmin.get()))
            self._save_local_config("shipping_tier1", float(self.entry_st1.get()))
            self._save_local_config("shipping_tier2", float(self.entry_st2.get()))
            self._save_local_config("shipping_tier3", float(self.entry_st3.get()))
            
            langs = [l for l, v in self.search_lang_vars.items() if v.get()]
            rarities = [r for r, v in self.search_rarity_vars.items() if v.get()]
            self._save_local_config("langs", langs)
            self._save_local_config("rarities", rarities)
            self._save_local_config("zero_only", self.var_zero.get())
            self._save_local_config("exclude_graded", self.var_exc_grad.get())
        except Exception as e:
            self.log(f"Errore parsing parametri: {e}", "error")

    def start_test(self):
        self._save_search_config()
        
        selected_indices = self.search_exp_listbox.curselection()
        if not selected_indices:
            messagebox.showerror("Errore", "Seleziona almeno un'espansione dalla lista.")
            return
            
        exp_ids = [self.search_exp_map[i] for i in selected_indices]
        
        try:
            p_min, p_max = float(self.entry_pmin.get()), float(self.entry_pmax.get())
            d_min, dp_min = float(self.entry_dmin.get()), float(self.entry_dpmin.get())
            t1, t2, t3 = float(self.entry_st1.get()), float(self.entry_st2.get()), float(self.entry_st3.get())
        except ValueError:
            messagebox.showerror("Errore", "Verifica che tutti i campi numerici siano validi.")
            return

        langs = [l for l, v in self.search_lang_vars.items() if v.get()]
        rarities = [r for r, v in self.search_rarity_vars.items() if v.get()]
        
        self.btn_run_search.config(text=f"RICERCA IN CORSO ({len(exp_ids)} espansioni)...", state=tk.DISABLED)
        
        for item in self.tree.get_children():
            self.tree.delete(item)
        self.deals_metadata.clear()
        self.current_selected_deal = None
        self.btn_send_tg.config(state=tk.DISABLED)
        self.log(f"Avvio ricerca su {len(exp_ids)} espansioni...", "scan")

        threading.Thread(target=self._run_async_fetch_multi, args=(
            exp_ids, langs, rarities, p_min, p_max, d_min, dp_min, 
            self.var_zero.get(), self.var_exc_grad.get(), t1, t2, t3
        ), daemon=True).start()

    def _run_async_fetch_multi(self, exp_ids, langs, rarities, p_min, p_max, d_min, dp_min, zero_only, exclude_graded, t1, t2, t3):
        all_deals = []
        try:
            loop = asyncio.new_event_loop()
            asyncio.set_event_loop(loop)
            
            for index, exp_id in enumerate(exp_ids):
                self.after(0, lambda idx=index: self.btn_run_search.config(text=f"RICERCA IN CORSO ({idx+1}/{len(exp_ids)})..."))
                blueprints_list = loop.run_until_complete(fetch_blueprints_for_expansion(exp_id))
                blueprints_map = {str(bp["id"]): bp for bp in blueprints_list} if blueprints_list else {}
                
                data = loop.run_until_complete(fetch_expansion_products(exp_id))
                deals = analyze_products(data, blueprints_map, langs, rarities, p_min, p_max, d_min, dp_min, zero_only, 
                                         shipping_t1=t1, shipping_t2=t2, shipping_t3=t3, exclude_graded=exclude_graded)
                all_deals.extend(deals)
            
            loop.close()
            self.after(0, self._on_fetch_success, all_deals)
        except Exception as e:
            self.after(0, self._on_fetch_error, str(e))

    def _on_fetch_success(self, deals):
        self.btn_run_search.config(text="🚀 AVVIA RICERCA DI TEST SULLA SELEZIONE", state=tk.NORMAL)
        self.log(f"Ricerca completata: {len(deals)} risultati.", "info")
        
        for d in deals:
            iid = self.tree.insert('', tk.END, values=(
                d['blueprint_id'], d.get('card_name', 'Sconosciuto'), d['language'].upper(),
                f"{d['price1']}€", f"{d['price2']}€", f"{d['diff_abs']}€", f"{d['diff_pct']}%",
                d['url'], d.get('card_number', '')
            ))
            self.deals_metadata[iid] = d

    def _on_fetch_error(self, err_msg):
        self.btn_run_search.config(text="🚀 AVVIA RICERCA DI TEST SULLA SELEZIONE", state=tk.NORMAL)
        self.log(f"Errore ricerca: {err_msg}", "error")
        messagebox.showerror("Errore API", f"Si è verificato un errore:\n{err_msg}")

    def sort_column(self, col, reverse):
        l = [(self.tree.set(k, col), k) for k in self.tree.get_children('')]
        def try_float(v):
            try: return float(v.replace('%', '').replace('€', '').strip())
            except: return v.lower()
        l.sort(key=lambda t: try_float(t[0]), reverse=reverse)
        for index, (val, k) in enumerate(l):
            self.tree.move(k, '', index)
        self.tree.heading(col, command=lambda: self.sort_column(col, not reverse))

    def on_double_click(self, event):
        item_id = self.tree.focus()
        if not item_id: return
        url = self.tree.item(item_id)['values'][7]
        if url: webbrowser.open(url)

    def on_select(self, event):
        item_id = self.tree.focus()
        if not item_id: return
        item = self.tree.item(item_id)
        blueprint_id = item['values'][0]
        self.current_coll_num = item['values'][8]
        self.current_selected_deal = self.deals_metadata.get(item_id)
        
        self.btn_mkm_view.config(state=tk.NORMAL)
        self.btn_mkm_price.config(state=tk.NORMAL)
        self.btn_send_tg.config(state=tk.NORMAL)
        self.lbl_mkm_info.config(text="")
        self.lbl_image.config(text="Caricamento...", image='')
        threading.Thread(target=self._fetch_and_show_image, args=(blueprint_id,), daemon=True).start()

    def open_mkm_page(self):
        if not self.current_coll_num: return
        webbrowser.open(f"https://www.cardmarket.com/en/OnePiece/Products/Search?searchString={self.current_coll_num}")

    def fetch_mkm_preview(self):
        if not self.current_coll_num: return
        self.lbl_mkm_info.config(text="Recupero prezzi MKM...")
        threading.Thread(target=self._mkm_scraping_thread, daemon=True).start()

    def _mkm_scraping_thread(self):
        try:
            url = f"https://www.cardmarket.com/en/OnePiece/Products/Search?searchString={self.current_coll_num}"
            headers = {"User-Agent": "Mozilla/5.0"}
            with httpx.Client(headers=headers, follow_redirects=True) as client:
                html = client.get(url, timeout=10.0).text
                def ext(l):
                    m = re.search(rf'<dt class="col-6 col-xl-5">{l}</dt>\s*<dd class="col-6 col-xl-7"><span>(.*?)</span>', html)
                    return m.group(1).replace("&nbsp;", " ") if m else "N/D"
                res = f"Low: {ext('From')}\nTrend: {ext('Price Trend')}\nAvg 30d: {ext('30-days average price')}"
                self.after(0, lambda: self.lbl_mkm_info.config(text=res))
        except:
            self.after(0, lambda: self.lbl_mkm_info.config(text="Errore Scraping (Cloudflare?)"))

    def _fetch_and_show_image(self, blueprint_id):
        try:
            url = f"https://api.cardtrader.com/api/v2/blueprints/{blueprint_id}"
            headers = {"Authorization": f"Bearer {os.getenv('CARDTRADER_API_KEY')}", "Accept": "application/json"}
            resp = httpx.get(url, headers=headers, timeout=10.0)
            resp.raise_for_status()
            img_path = (resp.json().get("image") or {}).get("url", "")
            if img_path:
                full_url = f"https://www.cardtrader.com{img_path}"
                if self.current_selected_deal: self.current_selected_deal['img_url'] = full_url
                img_data = httpx.get(full_url, timeout=10.0).content
                img = Image.open(BytesIO(img_data))
                img.thumbnail((230, 350))
                self.after(0, self._update_image, ImageTk.PhotoImage(img))
            else:
                self.after(0, self._update_image, None, "No Image")
        except:
            self.after(0, self._update_image, None, "Errore API")

    def _update_image(self, photo, text=""):
        if photo:
            self.lbl_image.config(image=photo, text="")
            self.current_image = photo
        else:
            self.lbl_image.config(image='', text=text)

    def send_to_telegram(self):
        if not self.current_selected_deal: return
        d = self.current_selected_deal
        alert_data = {
            "name": d.get('card_name', '?'), "p1": d.get('price1', 0), "p2": d.get('price2', 0),
            "diff_pct": d.get('diff_pct', 0), "diff_abs": d.get('diff_abs', 0),
            "url": d.get('url', ''), "img_url": d.get('img_url', ''), "language": d.get('language', '?'),
            "card_number": d.get('card_number', '')
        }
        self.btn_send_tg.config(state=tk.DISABLED, text="INVIO IN CORSO...")
        threading.Thread(target=self._run_send_tg, args=(alert_data,), daemon=True).start()

    def _run_send_tg(self, alert_data):
        try:
            if asyncio.run(notifier.send_card_alert(alert_data)):
                self.after(0, self.log, "Segnalazione manuale inviata su Telegram!", "deal")
            else:
                self.after(0, self.log, "Errore invio Telegram.", "error")
        except Exception as e:
            self.after(0, self.log, f"Errore critico TG: {e}", "error")
        finally:
            self.after(0, lambda: self.btn_send_tg.config(state=tk.NORMAL, text="📢 PUBBLICA SU TELEGRAM"))

    def _init_telegram_section(self):
        frame = tk.Frame(self.main_area, bg="#1E1E2E")
        self.sections["telegram"] = frame
        
        canvas = tk.Canvas(frame, bg="#1E1E2E", highlightthickness=0)
        scrollbar = ttk.Scrollbar(frame, orient=tk.VERTICAL, command=canvas.yview)
        scroll_frame = ttk.Frame(canvas)
        scroll_frame.bind("<Configure>", lambda e: canvas.configure(scrollregion=canvas.bbox("all")))
        canvas.create_window((0, 0), window=scroll_frame, anchor="nw")
        canvas.configure(yscrollcommand=scrollbar.set)
        
        canvas.pack(side=tk.LEFT, fill=tk.BOTH, expand=True, padx=10, pady=10)
        scrollbar.pack(side=tk.RIGHT, fill=tk.Y)
        canvas.bind_all("<MouseWheel>", lambda e: canvas.yview_scroll(int(-1*(e.delta/120)), "units"))

        ttk.Label(scroll_frame, text="📢 Configurazione Bot Autonomo (Cloud)", style="Title.TLabel").pack(pady=(10, 20), padx=20, anchor=tk.W)
        
        ttk.Label(scroll_frame, text="Questi parametri controllano il comportamento del bot che gira su GitHub Actions.", 
                  style="Small.TLabel").pack(padx=20, pady=(0, 10), anchor=tk.W)

        # ----- Parametri Scanner Cloud -----
        f_params = ttk.LabelFrame(scroll_frame, text="Soglie e Logica Notifiche", padding=15)
        f_params.pack(fill=tk.X, padx=20, pady=10)
        
        # Filtro Logic Mode
        row_mode = ttk.Frame(f_params); row_mode.pack(fill=tk.X, pady=5)
        ttk.Label(row_mode, text="Modalità Filtro Offerta:").pack(side=tk.LEFT, padx=(0,10))
        self.var_tg_mode = tk.StringVar(value="OR")
        ttk.Radiobutton(row_mode, text="OR (Basta un Gap)", variable=self.var_tg_mode, value="OR").pack(side=tk.LEFT, padx=5)
        ttk.Radiobutton(row_mode, text="AND (Entrambi i Gap)", variable=self.var_tg_mode, value="AND").pack(side=tk.LEFT, padx=5)
        ttk.Radiobutton(row_mode, text="Solo Diff €", variable=self.var_tg_mode, value="DIFF_ABS").pack(side=tk.LEFT, padx=5)
        ttk.Radiobutton(row_mode, text="Solo Diff %", variable=self.var_tg_mode, value="DIFF_PCT").pack(side=tk.LEFT, padx=5)

        row_th = ttk.Frame(f_params); row_th.pack(fill=tk.X, pady=5)
        ttk.Label(row_th, text="Gap Minimo (€):").pack(side=tk.LEFT, padx=(0,5))
        self.tg_diff_abs = ttk.Entry(row_th, width=6); self.tg_diff_abs.pack(side=tk.LEFT, padx=5)
        ttk.Label(row_th, text="Gap Minimo (%):").pack(side=tk.LEFT, padx=(20,5))
        self.tg_diff_pct = ttk.Entry(row_th, width=6); self.tg_diff_pct.pack(side=tk.LEFT, padx=5)

        row_px = ttk.Frame(f_params); row_px.pack(fill=tk.X, pady=5)
        ttk.Label(row_px, text="Prezzo Min (€):").pack(side=tk.LEFT, padx=(0,5))
        self.tg_p_min = ttk.Entry(row_px, width=6); self.tg_p_min.pack(side=tk.LEFT, padx=5)
        ttk.Label(row_px, text="Prezzo Max (€):").pack(side=tk.LEFT, padx=(20,5))
        self.tg_p_max = ttk.Entry(row_px, width=6); self.tg_p_max.pack(side=tk.LEFT, padx=5)

        # Shipping Tiers TG
        f_ship = ttk.LabelFrame(scroll_frame, text="Tiers di Spedizione Stimata (Bot)", padding=15)
        f_ship.pack(fill=tk.X, padx=20, pady=10)
        row_s = ttk.Frame(f_ship); row_s.pack(fill=tk.X, pady=5)
        ttk.Label(row_s, text="T1 (<20€):").pack(side=tk.LEFT)
        self.tg_st1 = ttk.Entry(row_s, width=6); self.tg_st1.pack(side=tk.LEFT, padx=5)
        ttk.Label(row_s, text="T2 (20-100€):").pack(side=tk.LEFT, padx=(15,0))
        self.tg_st2 = ttk.Entry(row_s, width=6); self.tg_st2.pack(side=tk.LEFT, padx=5)
        ttk.Label(row_s, text="T3 (>100€):").pack(side=tk.LEFT, padx=(15,0))
        self.tg_st3 = ttk.Entry(row_s, width=6); self.tg_st3.pack(side=tk.LEFT, padx=5)

        # Filtri Base
        f_filters = ttk.LabelFrame(scroll_frame, text="Lingue e Filtri Extra", padding=15)
        f_filters.pack(fill=tk.X, padx=20, pady=10)
        
        row_l = ttk.Frame(f_filters); row_l.pack(fill=tk.X, pady=5)
        ttk.Label(row_l, text="Lingue:").pack(side=tk.LEFT, padx=5)
        self.tg_lang_frame = ttk.Frame(row_l)
        self.tg_lang_frame.pack(side=tk.LEFT)
        self.tg_lang_vars = {}
        ttk.Label(self.tg_lang_frame, text="Caricamento...").pack(side=tk.LEFT, padx=3)

        row_chk = ttk.Frame(f_filters); row_chk.pack(fill=tk.X, pady=5)
        self.tg_var_zero = tk.BooleanVar(value=False)
        ttk.Checkbutton(row_chk, text="Pubblica SOLO offerte CardTrader Zero", variable=self.tg_var_zero).pack(side=tk.LEFT, padx=5)
        self.tg_var_exc_grad = tk.BooleanVar(value=False)
        ttk.Checkbutton(row_chk, text="Escludi Carte Gradate (PSA, BGS, ecc.)", variable=self.tg_var_exc_grad).pack(side=tk.LEFT, padx=20)
        
        # Tempistiche
        f_time = ttk.LabelFrame(scroll_frame, text="Tempistiche e Delay", padding=15)
        f_time.pack(fill=tk.X, padx=20, pady=10)
        row_t = ttk.Frame(f_time); row_t.pack(fill=tk.X, pady=5)
        ttk.Label(row_t, text="Pausa tra scansioni espansioni (sec):").pack(side=tk.LEFT)
        self.tg_delay_exp = ttk.Entry(row_t, width=6); self.tg_delay_exp.pack(side=tk.LEFT, padx=5)
        ttk.Label(row_t, text="Pausa tra ciclo globale (min):").pack(side=tk.LEFT, padx=(20,0))
        self.tg_delay_cycle = ttk.Entry(row_t, width=6); self.tg_delay_cycle.pack(side=tk.LEFT, padx=5)

        # Bottoni Azione
        f_actions = ttk.Frame(scroll_frame)
        f_actions.pack(fill=tk.X, padx=20, pady=20)
        
        ttk.Button(f_actions, text="💾 SALVA CONFIGURAZIONE SU FIREBASE", command=self.tg_save_settings, style="Accent.TButton").pack(side=tk.LEFT, padx=5)
        ttk.Button(f_actions, text="🗑 PULISCI REGISTRO DEAL", command=self.tg_clear_history, style="Danger.TButton").pack(side=tk.RIGHT, padx=5)
        ttk.Button(f_actions, text="🚀 FORZA SCANSIONE ORA (LOCALE)", command=self.tg_force_scan).pack(side=tk.RIGHT, padx=5)

        # Inizializza dati al primo avvio
        self.after(1000, self.tg_load_settings)

    # ==========================================
    # LOGICA TELEGRAM BOT
    # ==========================================
    def tg_load_settings(self):
        threading.Thread(target=self._run_tg_load, daemon=True).start()

    def _run_tg_load(self):
        try:
            doc = db_manager.db.collection("system").document("telegram_bot_settings").get()
            if doc.exists:
                cfg = doc.to_dict()
                self.after(0, self._apply_tg_settings, cfg)
                self.after(0, self.log, "Configurazione Telegram scaricata da Firestore.", "info")
            else:
                self.after(0, self.log, "Nessuna configurazione TG trovata su Firestore. Uso default.", "system")
        except Exception as e:
            self.after(0, self.log, f"Errore load configurazione TG: {e}", "error")

    def _apply_tg_settings(self, cfg):
        self._last_tg_cfg = cfg
        self.var_tg_mode.set(cfg.get("filter_mode", "OR"))
        
        def set_entry(entry, val):
            entry.delete(0, tk.END)
            entry.insert(0, str(val))
            
        set_entry(self.tg_diff_abs, cfg.get("diff_abs_min", 2.0))
        set_entry(self.tg_diff_pct, cfg.get("diff_pct_min", 25.0))
        set_entry(self.tg_p_min, cfg.get("price_min", 1.0))
        set_entry(self.tg_p_max, cfg.get("price_max", 1000.0))
        set_entry(self.tg_st1, cfg.get("shipping_tier1", 3.6))
        set_entry(self.tg_st2, cfg.get("shipping_tier2", 7.9))
        set_entry(self.tg_st3, cfg.get("shipping_tier3", 16.6))
        set_entry(self.tg_delay_exp, cfg.get("delay_between_expansions", 15))
        set_entry(self.tg_delay_cycle, cfg.get("delay_between_cycles_mins", 60))
        
        self.tg_var_zero.set(cfg.get("zero_only", False))
        self.tg_var_exc_grad.set(cfg.get("exclude_graded", True))
        
        active_langs = cfg.get("languages", ["en", "jp"])
        for lang, var in self.tg_lang_vars.items():
            var.set(lang in active_langs)

    def tg_save_settings(self):
        try:
            cfg = {
                "filter_mode": self.var_tg_mode.get(),
                "diff_abs_min": float(self.tg_diff_abs.get()),
                "diff_pct_min": float(self.tg_diff_pct.get()),
                "price_min": float(self.tg_p_min.get()),
                "price_max": float(self.tg_p_max.get()),
                "shipping_tier1": float(self.tg_st1.get()),
                "shipping_tier2": float(self.tg_st2.get()),
                "shipping_tier3": float(self.tg_st3.get()),
                "delay_between_expansions": int(self.tg_delay_exp.get()),
                "delay_between_cycles_mins": int(self.tg_delay_cycle.get()),
                "zero_only": self.tg_var_zero.get(),
                "exclude_graded": self.tg_var_exc_grad.get(),
                "languages": [l for l, v in self.tg_lang_vars.items() if v.get()]
            }
            threading.Thread(target=self._run_tg_save, args=(cfg,), daemon=True).start()
        except ValueError:
            messagebox.showerror("Errore", "Verifica che tutti i valori numerici siano corretti.")

    def _run_tg_save(self, cfg):
        try:
            db_manager.db.collection("system").document("telegram_bot_settings").set(cfg)
            self.after(0, self.log, "Configurazione Telegram SALVATA con successo su Firestore!", "deal")
            self.after(0, lambda: messagebox.showinfo("Salvataggio", "Configurazione salvata con successo. Il bot cloud la leggerà al prossimo ciclo."))
        except Exception as e:
            self.after(0, self.log, f"Errore salvataggio config TG: {e}", "error")

    def tg_clear_history(self):
        if messagebox.askyesno("Conferma Pulizia", "Vuoi svuotare il registro dei deal pubblicati?\nIl bot potrebbe ripubblicare le stesse offerte."):
            threading.Thread(target=self._run_clear_history, daemon=True).start()

    def _run_clear_history(self):
        try:
            db_manager.clear_deal_registry()
            self.after(0, self.log, "Registro Deal (Cronologia Telegram) svuotato!", "info")
            self.after(0, lambda: messagebox.showinfo("Pulizia Completata", "Registro Deal svuotato."))
        except Exception as e:
            self.after(0, self.log, f"Errore pulizia registro: {e}", "error")

    def tg_force_scan(self):
        import subprocess
        self.log("Avvio scansione forzata locale (crawler_service.py --once)...", "scan")
        threading.Thread(target=lambda: subprocess.Popen([sys.executable, "crawler_service.py", "--once"]), daemon=True).start()

if __name__ == "__main__":
    app = MasterDashboard()
    app.mainloop()
