import tkinter as tk
from tkinter import ttk, messagebox
import threading
import asyncio
import time
import re
from datetime import datetime
import db_manager
from engine_async import run_scan_for_expansion
from telegram_utils import notifier

# Colori log (stile Admin Console)
COLORS = {
    "info": "#4FC3F7", "deal": "#66BB6A", "scan": "#FFA726",
    "error": "#EF5350", "wait": "#AB47BC", "system": "#B0BEC5",
}

class TelegramConsole(tk.Toplevel):
    def __init__(self, master=None):
        super().__init__(master)
        self.title("📢 Console Bot Telegram")
        self.geometry("1400x900")
        self.minsize(900, 600)
        self.configure(bg="#1E1E2E")
        self.bot_is_running = False
        self._stop_event = threading.Event()
        self._scan_thread = None
        self._session_published = 0
        self._session_skipped = 0

        style = ttk.Style(self)
        style.theme_use("clam")
        style.configure(".", background="#1E1E2E", foreground="#FFFFFF", font=("Segoe UI", 10))
        style.configure("TLabelframe", background="#1E1E2E", foreground="#89B4FA", font=("Segoe UI", 10, "bold"))
        style.configure("TLabelframe.Label", background="#1E1E2E", foreground="#89B4FA")
        style.configure("TLabel", background="#1E1E2E", foreground="#FFFFFF")
        style.configure("TCheckbutton", background="#1E1E2E", foreground="#FFFFFF")
        style.configure("TButton", padding=5, font=("Segoe UI", 10))
        style.configure("TEntry", fieldbackground="#000000", foreground="#00FF00",
                        insertcolor="#FFFFFF", bordercolor="#89B4FA", padding=5)
        style.configure("Title.TLabel", font=("Segoe UI", 14, "bold"), foreground="#F9E2AF", background="#1E1E2E")
        style.configure("Status.TLabel", font=("Segoe UI", 12, "bold"), foreground="#A6E3A1", background="#1E1E2E")
        style.configure("Small.TLabel", font=("Segoe UI", 9, "italic"), foreground="#BAC2DE", background="#1E1E2E")
        style.configure("Accent.TButton", background="#89B4FA", foreground="#1E1E2E", font=("Segoe UI", 10, "bold"))
        style.map("Accent.TButton", background=[("active", "#74C7EC")])
        style.configure("Danger.TButton", background="#F38BA8", foreground="#1E1E2E", font=("Segoe UI", 9, "bold"))
        style.map("Danger.TButton", background=[("active", "#EF5350")])

        # Layout 2 colonne
        paned = ttk.PanedWindow(self, orient=tk.HORIZONTAL)
        paned.pack(fill=tk.BOTH, expand=True, padx=8, pady=8)

        left_panel = ttk.Frame(paned)
        paned.add(left_panel, weight=3)
        canvas = tk.Canvas(left_panel, bg="#1E1E2E", highlightthickness=0)
        scrollbar = ttk.Scrollbar(left_panel, orient=tk.VERTICAL, command=canvas.yview)
        self.left_scroll_frame = ttk.Frame(canvas)
        self.left_scroll_frame.bind("<Configure>", lambda e: canvas.configure(scrollregion=canvas.bbox("all")))
        canvas.create_window((0, 0), window=self.left_scroll_frame, anchor="nw")
        canvas.configure(yscrollcommand=scrollbar.set)
        canvas.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        scrollbar.pack(side=tk.RIGHT, fill=tk.Y)
        canvas.bind_all("<MouseWheel>", lambda e: canvas.yview_scroll(int(-1*(e.delta/120)), "units"))
        self._build_left_panel(self.left_scroll_frame)

        right_panel = ttk.Frame(paned)
        paned.add(right_panel, weight=2)
        self._build_right_panel(right_panel)

        self.after(300, self.load_settings)
        self.log("Console Telegram Bot avviata.", "system")

    # === PLACEHOLDER METHODS (verranno implementati nei prossimi passi) ===
    def _build_left_panel(self, parent):
        ttk.Label(parent, text="📢 Bot Telegram — Pannello di Controllo", style="Title.TLabel").pack(pady=(5,10), anchor=tk.W, padx=5)

        # --- Stato Bot ---
        f_status = ttk.LabelFrame(parent, text="Stato Bot Telegram", padding=8)
        f_status.pack(fill=tk.X, padx=5, pady=5)
        row = ttk.Frame(f_status); row.pack(fill=tk.X)
        self.lbl_bot_status = ttk.Label(row, text="● OFFLINE", style="Status.TLabel", foreground="#F38BA8")
        self.lbl_bot_status.pack(side=tk.LEFT, padx=5)
        self.btn_toggle_bot = ttk.Button(row, text="ACCENDI", command=self.toggle_bot, style="Accent.TButton")
        self.btn_toggle_bot.pack(side=tk.RIGHT, padx=5)
        row2 = ttk.Frame(f_status); row2.pack(fill=tk.X, pady=(4,0))
        self.lbl_last_run = ttk.Label(row2, text="Ultimo Controllo: ---", style="Small.TLabel")
        self.lbl_last_run.pack(side=tk.LEFT, padx=5)
        self.lbl_next_run = ttk.Label(row2, text="Prossimo: ---", style="Small.TLabel")
        self.lbl_next_run.pack(side=tk.RIGHT, padx=5)

        # --- Impostazioni Ciclo ---
        f_cycle = ttk.LabelFrame(parent, text="⏱ Impostazioni Ciclo", padding=8)
        f_cycle.pack(fill=tk.X, padx=5, pady=5)
        r1 = ttk.Frame(f_cycle); r1.pack(fill=tk.X, pady=2)
        ttk.Label(r1, text="Intervallo (ore):").pack(side=tk.LEFT, padx=5)
        self.entry_interval = ttk.Entry(r1, width=5); self.entry_interval.pack(side=tk.LEFT, padx=3)
        ttk.Label(r1, text="Freq. Invio (sec):").pack(side=tk.LEFT, padx=10)
        self.entry_pub_delay = ttk.Entry(r1, width=5); self.entry_pub_delay.pack(side=tk.LEFT, padx=3)

        # --- Filtri Pubblicazione ---
        f_pub = ttk.LabelFrame(parent, text="📤 Filtri Pubblicazione Telegram", padding=8)
        f_pub.pack(fill=tk.X, padx=5, pady=5)
        self.var_filter_mode = tk.StringVar(value="both")
        r_mode = ttk.Frame(f_pub); r_mode.pack(fill=tk.X, pady=2)
        ttk.Radiobutton(r_mode, text="Solo Diff €", variable=self.var_filter_mode, value="diff_euro").pack(side=tk.LEFT, padx=5)
        ttk.Radiobutton(r_mode, text="Solo Diff %", variable=self.var_filter_mode, value="diff_pct").pack(side=tk.LEFT, padx=5)
        ttk.Radiobutton(r_mode, text="Entrambi (OR)", variable=self.var_filter_mode, value="both").pack(side=tk.LEFT, padx=5)
        r_thresh = ttk.Frame(f_pub); r_thresh.pack(fill=tk.X, pady=2)
        ttk.Label(r_thresh, text="Soglia Min (€):").pack(side=tk.LEFT, padx=5)
        self.entry_min_diff_euro = ttk.Entry(r_thresh, width=7); self.entry_min_diff_euro.pack(side=tk.LEFT, padx=3)
        ttk.Label(r_thresh, text="Soglia Min (%):").pack(side=tk.LEFT, padx=10)
        self.entry_min_diff_pct = ttk.Entry(r_thresh, width=7); self.entry_min_diff_pct.pack(side=tk.LEFT, padx=3)

        # --- Soglie Sniper ---
        f_sniper = ttk.LabelFrame(parent, text="🎯 Soglie Sniper", padding=8)
        f_sniper.pack(fill=tk.X, padx=5, pady=5)
        rs = ttk.Frame(f_sniper); rs.pack(fill=tk.X, pady=2)
        ttk.Label(rs, text="Gap Min (%):").pack(side=tk.LEFT, padx=5)
        self.entry_gap_pct = ttk.Entry(rs, width=7); self.entry_gap_pct.pack(side=tk.LEFT, padx=3)
        ttk.Label(rs, text="Gap Min (€):").pack(side=tk.LEFT, padx=10)
        self.entry_gap_euro = ttk.Entry(rs, width=7); self.entry_gap_euro.pack(side=tk.LEFT, padx=3)
        rz = ttk.Frame(f_sniper); rz.pack(fill=tk.X, pady=2)
        self.var_only_zero = tk.BooleanVar(value=False)
        ttk.Checkbutton(rz, text="Solo CardTrader Zero (Hub)", variable=self.var_only_zero).pack(side=tk.LEFT, padx=5)
        self.var_exclude_graded = tk.BooleanVar(value=False)
        ttk.Checkbutton(rz, text="Escludi Carte Gradate", variable=self.var_exclude_graded).pack(side=tk.LEFT, padx=10)
        self.var_use_visibility = tk.BooleanVar(value=True)
        ttk.Checkbutton(f_sniper, text="Solo espansioni 'VISIBILI'", variable=self.var_use_visibility).pack(anchor=tk.W, padx=5, pady=2)
        rt = ttk.Frame(f_sniper); rt.pack(fill=tk.X, pady=2)
        ttk.Label(rt, text="Sped. (<20€):").pack(side=tk.LEFT, padx=5)
        self.entry_ship_t1 = ttk.Entry(rt, width=5); self.entry_ship_t1.pack(side=tk.LEFT, padx=2)
        ttk.Label(rt, text="Sped. (20-100€):").pack(side=tk.LEFT, padx=10)
        self.entry_ship_t2 = ttk.Entry(rt, width=5); self.entry_ship_t2.pack(side=tk.LEFT, padx=2)
        ttk.Label(rt, text="Sped. (>100€):").pack(side=tk.LEFT, padx=10)
        self.entry_ship_t3 = ttk.Entry(rt, width=5); self.entry_ship_t3.pack(side=tk.LEFT, padx=2)

        # --- Filtri Globali ---
        f_filters = ttk.LabelFrame(parent, text="🌐 Filtri Globali", padding=8)
        f_filters.pack(fill=tk.X, padx=5, pady=5)
        ttk.Label(f_filters, text="Lingue attive:").pack(anchor=tk.W, padx=5)
        self.lang_row = ttk.Frame(f_filters); self.lang_row.pack(fill=tk.X, padx=5, pady=2)
        self.lang_vars = {}
        price_row = ttk.Frame(f_filters); price_row.pack(fill=tk.X, padx=5, pady=2)
        ttk.Label(price_row, text="Prezzo Min (€):").pack(side=tk.LEFT, padx=5)
        self.entry_price_min = ttk.Entry(price_row, width=7); self.entry_price_min.pack(side=tk.LEFT, padx=3)
        ttk.Label(price_row, text="Prezzo Max (€):").pack(side=tk.LEFT, padx=10)
        self.entry_price_max = ttk.Entry(price_row, width=7); self.entry_price_max.pack(side=tk.LEFT, padx=3)

        # --- Espansioni ---
        f_exp = ttk.LabelFrame(parent, text="🗂 Espansioni (Visibilità da Console Test)", padding=8)
        f_exp.pack(fill=tk.X, padx=5, pady=5)
        self.lbl_exp_count = ttk.Label(f_exp, text="Caricamento...", style="Small.TLabel")
        self.lbl_exp_count.pack(anchor=tk.W, padx=5)

        # --- Salva ---
        ttk.Button(parent, text="💾 SALVA CONFIGURAZIONE", command=self.save_settings, style="Accent.TButton").pack(fill=tk.X, padx=5, pady=8)

        # --- Azioni ---
        f_act = ttk.LabelFrame(parent, text="Azioni", padding=8)
        f_act.pack(fill=tk.X, padx=5, pady=5)
        r_act = ttk.Frame(f_act); r_act.pack(fill=tk.X, pady=2)
        self.btn_force_scan = ttk.Button(r_act, text="🚀 FORZA SCANSIONE ORA", command=self.force_scan, style="Accent.TButton")
        self.btn_force_scan.pack(side=tk.LEFT, padx=5, fill=tk.X, expand=True)
        ttk.Button(r_act, text="✈️ Test TG", command=self.test_telegram).pack(side=tk.LEFT, padx=5)
        r_act2 = ttk.Frame(f_act); r_act2.pack(fill=tk.X, pady=2)
        self.btn_clear_deals = ttk.Button(r_act2, text="🗑️ Pulisci Registro Deal Pubblicati", command=self.clear_deals, style="Danger.TButton")
        self.btn_clear_deals.pack(fill=tk.X, padx=5)

        # --- Statistiche ---
        f_stats = ttk.LabelFrame(parent, text="📊 Statistiche Sessione", padding=8)
        f_stats.pack(fill=tk.X, padx=5, pady=5)
        self.lbl_stat_published = ttk.Label(f_stats, text="Pubblicati (sessione): 0")
        self.lbl_stat_published.pack(anchor=tk.W, padx=5)
        self.lbl_stat_skipped = ttk.Label(f_stats, text="Scartati (duplicati): 0")
        self.lbl_stat_skipped.pack(anchor=tk.W, padx=5)
        self.lbl_stat_registry = ttk.Label(f_stats, text="Totale nel registro: ...", style="Small.TLabel")
        self.lbl_stat_registry.pack(anchor=tk.W, padx=5, pady=(2,0))

    def _build_right_panel(self, parent):
        ttk.Label(parent, text="📡 Activity Log (Real-Time)", style="Title.TLabel").pack(pady=(5,5), anchor=tk.W, padx=5)
        self.log_text = tk.Text(parent, bg="#11111B", fg="#CDD6F4", font=("Consolas", 9),
                                state="disabled", wrap=tk.WORD, relief=tk.FLAT, padx=8, pady=8)
        self.log_text.pack(fill=tk.BOTH, expand=True, padx=5, pady=(0,5))
        for tag, color in COLORS.items():
            self.log_text.tag_configure(tag, foreground=color)
        self.log_text.tag_configure("timestamp", foreground="#585B70")
        ttk.Button(parent, text="🗑️ Pulisci Log", command=self.clear_log).pack(anchor=tk.E, padx=5, pady=(0,5))

    def log(self, message, log_type="system"):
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

    def load_settings(self):
        threading.Thread(target=self._fetch_settings, daemon=True).start()

    def _fetch_settings(self):
        s = db_manager.get_telegram_bot_settings()
        self.after(0, self._apply_settings_ui, s)

    def _apply_settings_ui(self, s):
        def _set(entry, val):
            entry.delete(0, tk.END)
            entry.insert(0, str(val))

        _set(self.entry_interval, s.get("check_interval_hours", 3))
        _set(self.entry_pub_delay, s.get("publish_delay_seconds", 1.0))
        self.var_filter_mode.set(s.get("filter_mode", "both"))
        _set(self.entry_min_diff_euro, s.get("min_diff_euro", 5.0))
        _set(self.entry_min_diff_pct, s.get("min_diff_pct", 30.0))
        _set(self.entry_gap_pct, s.get("min_gap_pct", 150))
        _set(self.entry_gap_euro, s.get("min_gap_euro", 100))
        self.var_only_zero.set(s.get("only_zero", False))
        self.var_exclude_graded.set(s.get("exclude_graded", False))
        self.var_use_visibility.set(s.get("use_visibility_filter", True))
        _set(self.entry_ship_t1, s.get("shipping_tier1", 3.60))
        _set(self.entry_ship_t2, s.get("shipping_tier2", 7.90))
        _set(self.entry_ship_t3, s.get("shipping_tier3", 16.60))

        filters = s.get("global_filters", {})
        active_langs = filters.get("languages", ["en", "it", "jp", "fr"])
        available_langs = s.get("available_languages", ["en", "jp", "zh-CN", "kr", "fr", "it"])
        for w in self.lang_row.winfo_children():
            w.destroy()
        self.lang_vars.clear()
        for lang in available_langs:
            var = tk.BooleanVar(value=(lang in active_langs))
            self.lang_vars[lang] = var
            ttk.Checkbutton(self.lang_row, text=lang.upper(), variable=var).pack(side=tk.LEFT, padx=8)

        _set(self.entry_price_min, filters.get("min_price", 1.0))
        _set(self.entry_price_max, filters.get("max_price", 9999.0))

        # Carica conteggio espansioni e registro deal
        use_vis = self.var_use_visibility.get()
        exps = db_manager.get_active_expansions(15, only_visible=use_vis)
        self.lbl_exp_count.config(text=f"{len(exps)} espansioni {'visibili' if use_vis else 'totali'} caricate.")
        count = db_manager.get_published_deals_count()
        self.lbl_stat_registry.config(text=f"Totale nel registro: {count}")

        # Stato bot
        is_active = db_manager.get_telegram_bot_status()
        self._update_bot_status_ui(is_active)

        self.log("Impostazioni caricate da Firebase.", "info")

    def save_settings(self):
        try:
            langs = [l for l, v in self.lang_vars.items() if v.get()]
            settings = {
                "check_interval_hours": int(self.entry_interval.get()),
                "publish_delay_seconds": float(self.entry_pub_delay.get()),
                "filter_mode": self.var_filter_mode.get(),
                "min_diff_euro": float(self.entry_min_diff_euro.get()),
                "min_diff_pct": float(self.entry_min_diff_pct.get()),
                "min_gap_pct": int(self.entry_gap_pct.get()),
                "min_gap_euro": int(self.entry_gap_euro.get()),
                "only_zero": self.var_only_zero.get(),
                "exclude_graded": self.var_exclude_graded.get(),
                "use_visibility_filter": self.var_use_visibility.get(),
                "shipping_tier1": float(self.entry_ship_t1.get()),
                "shipping_tier2": float(self.entry_ship_t2.get()),
                "shipping_tier3": float(self.entry_ship_t3.get()),
                "global_filters": {
                    "languages": langs,
                    "min_price": float(self.entry_price_min.get()),
                    "max_price": float(self.entry_price_max.get())
                }
            }
            threading.Thread(target=db_manager.set_telegram_bot_settings, args=(settings,), daemon=True).start()
            self.log("💾 Configurazione Telegram salvata su Firebase!", "info")
        except ValueError as e:
            messagebox.showerror("Errore", f"Verifica i campi: {e}")

    def _update_bot_status_ui(self, is_active):
        self.bot_is_running = is_active
        if is_active:
            self.lbl_bot_status.config(text="● ONLINE", foreground="#A6E3A1")
            self.btn_toggle_bot.config(text="SPEGNI", style="Danger.TButton")
        else:
            self.lbl_bot_status.config(text="● OFFLINE", foreground="#F38BA8")
            self.btn_toggle_bot.config(text="ACCENDI", style="Accent.TButton")

    def toggle_bot(self):
        new_status = not self.bot_is_running
        self.log(f"Bot Telegram: {'ACCENSIONE' if new_status else 'SPEGNIMENTO'}...", "system")
        if new_status:
            self._start_bot()
        else:
            self._stop_bot()

    def _start_bot(self):
        db_manager.set_telegram_bot_status(True)
        self._update_bot_status_ui(True)
        self._stop_event.clear()
        self._scan_thread = threading.Thread(target=self._bot_loop, daemon=True)
        self._scan_thread.start()
        self.log("🟢 Bot Telegram AVVIATO!", "deal")

    def _stop_bot(self):
        db_manager.set_telegram_bot_status(False)
        self._stop_event.set()
        self._update_bot_status_ui(False)
        self.log("🛑 Bot Telegram FERMATO.", "error")

    def force_scan(self):
        if self._scan_thread and self._scan_thread.is_alive():
            self.log("⚠️ Una scansione è già in corso.", "error")
            return
        self.log("⚡ Scansione manuale forzata...", "scan")
        self.btn_force_scan.config(state=tk.DISABLED)
        threading.Thread(target=self._run_single_scan, daemon=True).start()

    def test_telegram(self):
        self.log("✈️ Invio test Telegram...", "scan")
        def run():
            success = asyncio.run(notifier.send_message("🚀 <b>Test Console Telegram Bot</b>: Funziona!"))
            if success:
                self.after(0, self.log, "✅ Messaggio test inviato!", "deal")
            else:
                self.after(0, self.log, "❌ Errore invio test.", "error")
        threading.Thread(target=run, daemon=True).start()

    def clear_deals(self):
        if messagebox.askyesno("Conferma", "Pulire il registro deal pubblicati?\nI deal verranno ripubblicati al prossimo ciclo."):
            def run():
                count = db_manager.clear_published_deals()
                self.after(0, self.log, f"🗑️ Rimossi {count} deal dal registro.", "info")
                self.after(0, lambda: self.lbl_stat_registry.config(text="Totale nel registro: 0"))
            threading.Thread(target=run, daemon=True).start()

    def _build_filters(self):
        langs = [l for l, v in self.lang_vars.items() if v.get()]
        try:
            return {
                "languages": langs,
                "rarities": [],
                "min_price": float(self.entry_price_min.get()),
                "max_price": float(self.entry_price_max.get()),
                "min_diff": 2.0,
                "min_diff_pct": 25.0,
                "only_zero": self.var_only_zero.get(),
                "exclude_graded": self.var_exclude_graded.get(),
                "shipping_tier1": float(self.entry_ship_t1.get()),
                "shipping_tier2": float(self.entry_ship_t2.get()),
                "shipping_tier3": float(self.entry_ship_t3.get()),
            }
        except ValueError:
            return {"languages": langs, "rarities": [], "min_price": 1.0, "max_price": 9999.0,
                    "min_diff": 2.0, "min_diff_pct": 25.0, "only_zero": False, "exclude_graded": False,
                    "shipping_tier1": 3.6, "shipping_tier2": 7.9, "shipping_tier3": 16.6}

    def _bot_loop(self):
        """Loop principale del bot Telegram — gira in un thread dedicato."""
        while not self._stop_event.is_set():
            try:
                self._run_single_scan()
            except Exception as e:
                self.after(0, self.log, f"❌ Errore nel ciclo bot: {e}", "error")

            # Attendi intervallo configurato
            try:
                hours = int(self.entry_interval.get())
            except ValueError:
                hours = 3
            self.after(0, lambda h=hours: self.lbl_next_run.config(
                text=f"Prossimo: tra {h}h"))
            # Attesa interrompibile
            if self._stop_event.wait(timeout=hours * 3600):
                break  # Stop richiesto

    def _run_single_scan(self):
        """Esegue una singola scansione e pubblica i deal su Telegram."""
        filters = self._build_filters()
        use_vis = self.var_use_visibility.get()

        try:
            gap_pct = int(self.entry_gap_pct.get())
            gap_euro = int(self.entry_gap_euro.get())
            pub_delay = float(self.entry_pub_delay.get())
            filter_mode = self.var_filter_mode.get()
            min_diff_euro = float(self.entry_min_diff_euro.get())
            min_diff_pct = float(self.entry_min_diff_pct.get())
        except ValueError:
            gap_pct, gap_euro, pub_delay = 150, 100, 1.0
            filter_mode, min_diff_euro, min_diff_pct = "both", 5.0, 30.0

        gap_pct_threshold = gap_pct / 100 + 1
        gap_euro_threshold = gap_euro

        expansions = db_manager.get_active_expansions(15, only_visible=use_vis)
        if not expansions:
            self.after(0, self.log, "❌ Nessuna espansione trovata.", "error")
            self.after(0, lambda: self.btn_force_scan.config(state=tk.NORMAL))
            return

        self.after(0, self.log, f"🗂️ {len(expansions)} espansioni da scansionare.", "info")

        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)
        scan_published = 0
        scan_skipped = 0

        try:
            for i, exp in enumerate(expansions):
                if self._stop_event.is_set():
                    self.after(0, self.log, "🛑 Scansione interrotta.", "error")
                    break

                exp_name = exp.get("name", f"ID:{exp['id']}")
                self.after(0, self.log, f"🔍 [{i+1}/{len(expansions)}] {exp_name}...", "scan")

                try:
                    deals = loop.run_until_complete(run_scan_for_expansion(exp["id"], filters=filters))
                except Exception as e:
                    self.after(0, self.log, f"❌ Errore in {exp_name}: {e}", "error")
                    continue

                if not deals:
                    continue

                for deal in deals:
                    if self._stop_event.is_set():
                        break
                    p1 = deal["price1"]
                    p2 = deal.get("price2", p1)
                    if p1 <= 0:
                        continue

                    ratio = p2 / p1
                    diff_abs = p2 - p1
                    diff_pct_val = round((ratio - 1) * 100, 1)

                    # Soglia sniper
                    if not (ratio >= gap_pct_threshold or diff_abs >= gap_euro_threshold):
                        continue

                    # Filtro pubblicazione
                    passes = False
                    if filter_mode == "diff_euro":
                        passes = diff_abs >= min_diff_euro
                    elif filter_mode == "diff_pct":
                        passes = diff_pct_val >= min_diff_pct
                    else:  # both = OR
                        passes = diff_abs >= min_diff_euro or diff_pct_val >= min_diff_pct

                    if not passes:
                        continue

                    # Controllo duplicati
                    deal_key = f"{deal['blueprint_id']}_{deal['language']}_{p1}"
                    if db_manager.is_deal_already_published(deal_key):
                        scan_skipped += 1
                        self._session_skipped += 1
                        self.after(0, lambda s=self._session_skipped: self.lbl_stat_skipped.config(
                            text=f"Scartati (duplicati): {s}"))
                        continue

                    # Pubblica su Telegram
                    name = deal.get("card_name", "?")
                    lang = deal.get("language", "?").upper()
                    self.after(0, self.log,
                        f"   🎯 {name} [{lang}] — {p1}€ → {p2}€ (+{diff_pct_val}%, +{round(diff_abs,2)}€)", "deal")

                    alert_data = {
                        "name": name, "p1": p1, "p2": p2,
                        "diff_pct": diff_pct_val, "diff_abs": round(diff_abs, 2),
                        "url": deal.get("url", ""), "img_url": deal.get("image_url", ""),
                        "language": deal.get("language", "??"),
                        "card_number": deal.get("card_number", "")
                    }
                    try:
                        success = loop.run_until_complete(notifier.send_card_alert(alert_data))
                        if success:
                            db_manager.mark_deal_published(deal_key, deal)
                            scan_published += 1
                            self._session_published += 1
                            self.after(0, lambda s=self._session_published: self.lbl_stat_published.config(
                                text=f"Pubblicati (sessione): {s}"))
                        else:
                            self.after(0, self.log, f"   ⚠️ Telegram ha rifiutato {name}", "error")
                    except Exception as tg_err:
                        self.after(0, self.log, f"   ❌ Errore Telegram: {tg_err}", "error")

                    # Delay tra invii
                    time.sleep(pub_delay)

        finally:
            loop.close()

        db_manager.update_telegram_bot_last_run()
        now_str = datetime.now().strftime("%d/%m %H:%M:%S")
        self.after(0, lambda: self.lbl_last_run.config(text=f"Ultimo Controllo: {now_str}"))
        self.after(0, self.log,
            f"✅ Scansione completata — {scan_published} pubblicati, {scan_skipped} duplicati scartati.", "deal")
        self.after(0, lambda: self.btn_force_scan.config(state=tk.NORMAL))
        # Aggiorna conteggio registro
        count = db_manager.get_published_deals_count()
        self.after(0, lambda c=count: self.lbl_stat_registry.config(text=f"Totale nel registro: {c}"))


if __name__ == "__main__":
    root = tk.Tk()
    root.withdraw()
    app = TelegramConsole(root)
    app.protocol("WM_DELETE_WINDOW", lambda: (root.destroy()))
    root.mainloop()
