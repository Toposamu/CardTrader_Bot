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

# Bootstrap portatile: cwd + .env PRIMA di LocalDB / API (db_manager init eager)
from runtime_paths import ensure_app_workdir, env_file_path, get_app_dir, get_bundle_dir

ensure_app_workdir()
from dotenv import load_dotenv

load_dotenv(env_file_path())

# Import moduli bot
import db_manager
from engine_async import (
    run_scan_for_expansion,
    fetch_expansion_products,
    analyze_products,
    fetch_blueprints_for_expansion,
    resolve_card_image_url,
)
from catalog_sync import (
    check_new_expansions,
    sync_expansion_cards,
    refresh_game_meta,
    GAME_POKEMON,
    GAME_ONE_PIECE,
)

# Colori per i log
COLORS = {
    "info": "#4FC3F7", "deal": "#66BB6A", "scan": "#FFA726",
    "error": "#EF5350", "wait": "#AB47BC", "system": "#B0BEC5",
}

# Path CardMarket per gioco (idProduct locale, niente scrape)
MKM_GAME_PATH = {
    GAME_ONE_PIECE: "OnePiece",
    GAME_POKEMON: "Pokemon",
    1: "Magic",
}

POKEMON_FALLBACK_RARITIES = [
    "Common", "Uncommon", "Rare", "Holo Rare", "Promo", "Ultra Rare",
    "Secret Rare", "Shiny Holo Rare", "ACE Rare", "Fixed", "No Rarity",
    "Oversized", "Illustration Rare", "Special Illustration Rare",
    "Shiny Ultra Rare", "Futuristic Rare", "Double Rare",
]

ONE_PIECE_FALLBACK_RARITIES = [
    "Common", "Uncommon", "Rare", "Super Rare", "Secret Rare",
    "Alternate Art", "Promo", "Leader", "Special", "DON!!",
]


def _resolve_asset(*parts: str) -> str:
    """Logo/asset: prova cartella bundle (_MEIPASS), poi cartella app, poi sorgente."""
    candidates = (
        os.path.join(get_bundle_dir(), *parts),
        os.path.join(get_app_dir(), *parts),
        os.path.join(os.path.dirname(os.path.abspath(__file__)), *parts),
    )
    for path in candidates:
        if os.path.isfile(path):
            return path
    return candidates[0]


# Giochi supportati / predisposti (UI unica al lancio)
SUPPORTED_GAMES = [
    {
        "id": 15,
        "name": "One Piece TCG",
        "enabled": True,
        "blurb": "Attivo — catalogo e ricerca",
        "logo": "logo_onepiece.png",
        "accent": "#E6452F",
    },
    {
        "id": GAME_POKEMON,
        "name": "Pokémon",
        "enabled": True,
        "blurb": "Attivo — sync on-demand",
        "logo": "logo_pokemon.png",
        "accent": "#2890C8",
    },
    {
        "id": None,
        "name": "Magic",
        "enabled": False,
        "blurb": "In arrivo",
        "logo": "logo_magic.png",
        "accent": "#5A3C8C",
    },
]


class GameLauncher(tk.Tk):
    """Schermata iniziale: click sul logo/carta → apre MasterDashboard."""

    LOGO_SIZE = 168  # stessa dimensione per tutti i giochi

    def __init__(self):
        super().__init__()
        self.title("CardTrader Sniper — Scegli gioco")
        self.geometry("820x460")
        self.minsize(680, 400)
        self.configure(bg="#1E1E2E")
        self._logo_refs = []
        self._setup_styles()
        self._build()

    def _setup_styles(self):
        style = ttk.Style(self)
        style.theme_use("clam")
        style.configure(".", background="#1E1E2E", foreground="#CDD6F4", font=("Segoe UI", 10))
        style.configure("Hero.TLabel", font=("Segoe UI", 20, "bold"), foreground="#F9E2AF", background="#1E1E2E")
        style.configure("Sub.TLabel", font=("Segoe UI", 10), foreground="#BAC2DE", background="#1E1E2E")

    def _load_logo(self, filename: str):
        """Carica logo RGBA e lo adatta in un riquadro quadrato senza stretch."""
        path = _resolve_asset("assets", filename)
        try:
            src = Image.open(path).convert("RGBA")
            bbox = src.getbbox()
            if bbox:
                src = src.crop(bbox)
            box = self.LOGO_SIZE
            scale = min(box / max(src.width, 1), box / max(src.height, 1))
            new_w = max(1, int(src.width * scale))
            new_h = max(1, int(src.height * scale))
            resized = src.resize((new_w, new_h), Image.Resampling.LANCZOS)
            canvas = Image.new("RGBA", (box, box), (0, 0, 0, 0))
            canvas.paste(resized, ((box - new_w) // 2, (box - new_h) // 2), resized)
            photo = ImageTk.PhotoImage(canvas)
            self._logo_refs.append(photo)
            return photo
        except Exception as exc:
            print(f"[GameLauncher] logo non caricato ({path}): {exc}")
            return None

    def _build(self):
        ttk.Label(self, text="CardTrader Sniper", style="Hero.TLabel").pack(pady=(24, 4))
        ttk.Label(
            self,
            text="Clicca il logo del gioco per entrare. Solo avvio manuale — dati in locale (USB).",
            style="Sub.TLabel",
        ).pack(pady=(0, 16))

        box = tk.Frame(self, bg="#1E1E2E")
        box.pack(fill=tk.BOTH, expand=True, padx=28)

        for game in SUPPORTED_GAMES:
            card = tk.Frame(
                box,
                bg="#181825",
                highlightthickness=2,
                highlightbackground=game["accent"] if game["enabled"] else "#313244",
                cursor="hand2" if game["enabled"] else "arrow",
                padx=14,
                pady=14,
            )
            card.pack(side=tk.LEFT, expand=True, fill=tk.BOTH, padx=10)

            photo = self._load_logo(game["logo"])
            if photo:
                logo_lbl = tk.Label(card, image=photo, bg="#181825", cursor=card.cget("cursor"))
                logo_lbl.image = photo  # evita GC su Windows/Tk
            else:
                logo_lbl = tk.Label(
                    card,
                    text=game["name"][:2].upper(),
                    bg="#181825",
                    fg=game["accent"],
                    font=("Segoe UI", 28, "bold"),
                    width=8,
                    height=4,
                    cursor=card.cget("cursor"),
                )
            logo_lbl.pack()

            name_lbl = tk.Label(
                card,
                text=game["name"],
                bg="#181825",
                fg="#CDD6F4" if game["enabled"] else "#6C7086",
                font=("Segoe UI", 12, "bold"),
                cursor=card.cget("cursor"),
            )
            name_lbl.pack(pady=(10, 2))
            blurb_lbl = tk.Label(
                card,
                text=game["blurb"],
                bg="#181825",
                fg="#A6E3A1" if game["enabled"] else "#585B70",
                font=("Segoe UI", 9),
                cursor=card.cget("cursor"),
            )
            blurb_lbl.pack()

            if game["enabled"]:
                for w in (card, logo_lbl, name_lbl, blurb_lbl):
                    w.bind("<Button-1>", lambda _e, g=game: self._open_game(g))
                    w.bind("<Enter>", lambda _e, c=card, a=game["accent"]: c.configure(highlightbackground="#F9E2AF"))
                    w.bind("<Leave>", lambda _e, c=card, a=game["accent"]: c.configure(highlightbackground=a))

        ttk.Label(
            self,
            text="UI unificata: Catalogo · Ricerca  ·  (admin_console / test_console deprecati)",
            style="Sub.TLabel",
        ).pack(side=tk.BOTTOM, pady=12)

    def _open_game(self, game: dict):
        game_id = game.get("id")
        if not game.get("enabled") or game_id is None:
            return
        self.destroy()
        app = MasterDashboard(game_id=int(game_id), game_name=game["name"])
        app.mainloop()


class MasterDashboard(tk.Tk):
    BTN_AVVIA_IDLE = "▶  AVVIA"
    BTN_AVVIA_BUSY = "RICERCA…"

    def __init__(self, game_id: int = 15, game_name: str = "One Piece"):
        super().__init__()
        self.game_id = int(game_id)
        self.game_name = game_name
        self.title(f"CardTrader Sniper — {self.game_name}")
        self.geometry("1400x900")
        self.minsize(1100, 700)
        self.configure(bg="#1E1E2E")
        
        # Variabili di stato globali
        self.active_section = None
        
        self._setup_styles()
        self._build_layout()
        
        # Principale = catalogo espansioni (niente quota / modalità manuale)
        self.show_section("catalogo")
        
        self.log(f"Master Dashboard — {self.game_name}.", "system")

    def _setup_styles(self):
        style = ttk.Style(self)
        style.theme_use("clam")

        # Stile base Catppuccin Mocha
        style.configure(".", background="#1E1E2E", foreground="#FFFFFF", font=("Segoe UI", 10))
        
        # LabelFrames
        style.configure("TLabelframe", background="#1E1E2E", foreground="#89B4FA", font=("Segoe UI", 10, "bold"))
        style.configure("TLabelframe.Label", background="#1E1E2E", foreground="#89B4FA")
        
        # Entry scuri (coerenti col tema)
        style.configure(
            "TEntry",
            fieldbackground="#11111B",
            foreground="#CDD6F4",
            insertcolor="#CDD6F4",
            bordercolor="#45475A",
            padding=5,
        )
        style.map("TEntry", fieldbackground=[("focus", "#181825")])
        
        # Treeview scuro (lista espansioni + risultati ricerca)
        style.configure(
            "Treeview",
            background="#11111B",
            fieldbackground="#11111B",
            foreground="#CDD6F4",
            borderwidth=0,
            rowheight=24,
        )
        style.configure(
            "Treeview.Heading",
            background="#181825",
            foreground="#89B4FA",
            relief="flat",
            font=("Segoe UI", 9, "bold"),
        )
        style.map(
            "Treeview",
            background=[("selected", "#45475A")],
            foreground=[("selected", "#FFFFFF")],
        )
        
        # Testi specifici
        style.configure("Title.TLabel", font=("Segoe UI", 14, "bold"), foreground="#F9E2AF", background="#1E1E2E")
        style.configure("Status.TLabel", font=("Segoe UI", 12, "bold"), foreground="#A6E3A1", background="#1E1E2E")
        style.configure("Small.TLabel", font=("Segoe UI", 9, "italic"), foreground="#BAC2DE", background="#1E1E2E")
        
        # Bottoni
        style.configure("TButton", padding=5, font=("Segoe UI", 10))
        style.configure("Accent.TButton", background="#89B4FA", foreground="#1E1E2E", font=("Segoe UI", 10, "bold"))
        style.map("Accent.TButton", background=[("active", "#74C7EC")])
        style.configure(
            "Avvia.TButton",
            background="#A6E3A1",
            foreground="#1E1E2E",
            font=("Segoe UI", 11, "bold"),
            padding=(18, 8),
        )
        style.map("Avvia.TButton", background=[("active", "#94E2D5"), ("disabled", "#585B70")])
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
                 bg="#181825", fg="#89B4FA", pady=12).pack(fill=tk.X)
        tk.Label(
            self.sidebar,
            text=self.game_name,
            font=("Segoe UI", 10),
            bg="#181825",
            fg="#A6E3A1",
        ).pack(fill=tk.X, pady=(0, 8))
        ttk.Button(
            self.sidebar,
            text="← Cambia gioco",
            style="Menu.TButton",
            command=self._back_to_game_select,
        ).pack(fill=tk.X, pady=(0, 10), padx=10)
                 
        # Bottoni Navigazione (catalogo = schermata principale)
        self.btn_nav_cat = ttk.Button(self.sidebar, text="🗂 Catalogo", style="Menu.TButton",
                                      command=lambda: self.show_section("catalogo"))
        self.btn_nav_cat.pack(fill=tk.X, pady=5, padx=10)
        
        self.btn_nav_search = ttk.Button(self.sidebar, text="🔍 Ricerca", style="Menu.TButton",
                                         command=lambda: self.show_section("ricerca"))
        self.btn_nav_search.pack(fill=tk.X, pady=5, padx=10)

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
        self._init_catalogo_section()
        self._init_ricerca_section()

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
            # Ad ogni apertura Ricerca: refresh lingue/rarità da API+DB
            if section_name == "ricerca":
                self.fetch_languages_thread()
            
        # Highlight bottone attivo (Semplice)
        buttons = {
            "catalogo": self.btn_nav_cat,
            "ricerca": self.btn_nav_search,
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

    def _init_catalogo_section(self):
        frame = tk.Frame(self.main_area, bg="#1E1E2E")
        self.sections["catalogo"] = frame
        
        ttk.Label(frame, text="🗂 Catalogo espansioni", style="Title.TLabel").pack(pady=20, padx=20, anchor=tk.W)

        # ----- Azioni Globali -----
        f_actions = ttk.LabelFrame(frame, text="Database locale", padding=15)
        f_actions.pack(fill=tk.X, padx=20, pady=5)
        
        row_cat = ttk.Frame(f_actions)
        row_cat.pack(fill=tk.X)
        ttk.Label(row_cat, text=self.game_name).pack(side=tk.LEFT, padx=5)
        self.btn_check_expansions = ttk.Button(
            row_cat,
            text="Aggiorna database",
            command=self.check_expansions,
            style="Accent.TButton",
        )
        self.btn_check_expansions.pack(side=tk.LEFT, padx=10)
        self.btn_sync_db = ttk.Button(row_cat, text="Aggiorna carte mancanti (Sync)", command=self.sync_db_cards)
        self.btn_sync_db.pack(side=tk.RIGHT, padx=5)

        # ----- Lista Espansioni -----
        f_exp = ttk.LabelFrame(
            frame,
            text="Espansioni — click destro: nascondi / mostra  ·  attive in alto, nascoste in grigio in fondo",
            padding=15,
        )
        f_exp.pack(fill=tk.BOTH, expand=True, padx=20, pady=10)
        
        self.exp_tree = ttk.Treeview(f_exp, columns=("name",), show='tree')
        exp_scroll = ttk.Scrollbar(f_exp, orient=tk.VERTICAL, command=self.exp_tree.yview)
        self.exp_tree.configure(yscroll=exp_scroll.set)
        exp_scroll.pack(side=tk.RIGHT, fill=tk.Y)
        self.exp_tree.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        
        # Attive verde chiaro; nascoste grigio; sfondo tree scuro (stile Treeview)
        self.exp_tree.tag_configure("section", foreground="#89B4FA", font=("Segoe UI", 10, "bold"))
        self.exp_tree.tag_configure("excluded", foreground="#A6ADC8")
        self.exp_tree.tag_configure("active", foreground="#A6E3A1")  # light green OK
        
        self.exp_tree.bind("<Button-3>", self.toggle_exclude_expansion)
        
        self.all_expansions = []
        self.excluded_expansions = set()
        
        # Preferenze ricerca (lingue ecc.) in config.json; visibilità espansioni → DB locale
        self.config_file = "config.json"
        self._load_local_config()
        
        self.after(1500, self.load_expansions_startup_thread)
        self.after(500, self.fetch_languages_thread)

    # ==========================================
    # LOGICA LINGUE E CATALOGO
    # ==========================================
    def fetch_languages_thread(self):
        threading.Thread(target=self._run_fetch_dynamic_filters, daemon=True).start()

    def _game_config_section(self) -> dict:
        """Preferenze ricerca per gioco (non mischiare rarità OP con Pokémon)."""
        by_game = self.config_data.get("by_game") or {}
        section = by_game.get(str(self.game_id))
        if isinstance(section, dict):
            return section
        # Retrocompat One Piece: chiavi top-level
        if self.game_id == GAME_ONE_PIECE:
            return {
                "langs": self.config_data.get("langs"),
                "rarities": self.config_data.get("rarities"),
                "reverse_mode": self.config_data.get("reverse_mode", "all"),
                "first_edition_mode": self.config_data.get("first_edition_mode", "all"),
            }
        return {}

    def _save_game_config_keys(self, updates: dict):
        by_game = {}
        if os.path.exists(self.config_file):
            try:
                with open(self.config_file, "r", encoding="utf-8") as f:
                    data = json.load(f)
            except Exception:
                data = {}
        else:
            data = {}
        by_game = data.get("by_game") or {}
        section = dict(by_game.get(str(self.game_id)) or {})
        section.update(updates)
        by_game[str(self.game_id)] = section
        data["by_game"] = by_game
        # Retrocompat OP
        if self.game_id == GAME_ONE_PIECE:
            for k, v in updates.items():
                data[k] = v
        try:
            with open(self.config_file, "w", encoding="utf-8") as f:
                json.dump(data, f, indent=4)
            self.config_data = data
        except Exception as e:
            self.log(f"Errore salvataggio config gioco: {e}", "error")

    def _run_fetch_dynamic_filters(self):
        """Ad ogni apertura: lingue/rarità da API + catalogo locale (UI dinamica)."""
        game_id = self.game_id
        lang_list = []
        rarity_from_api = []
        try:
            from catalog_sync import fetch_category_filters
            lang_list, rarity_from_api = fetch_category_filters(game_id)
            if lang_list:
                db_manager.update_available_languages(lang_list, game_id=game_id)
            if rarity_from_api:
                db_manager.update_available_rarities(rarity_from_api, game_id=game_id)
        except Exception as e:
            self.after(0, self.log, f"Errore fetch filtri API: {e}", "error")

        if not lang_list:
            lang_list = db_manager.get_available_languages(game_id) or ["en", "jp", "it"]

        rarity_local = db_manager.get_known_rarities(game_id)
        rarity_saved = db_manager.get_available_rarities(game_id)
        fallback_rarities = (
            POKEMON_FALLBACK_RARITIES
            if game_id == GAME_POKEMON
            else ONE_PIECE_FALLBACK_RARITIES
        )
        rarity_list = []
        seen = set()
        for r in list(rarity_from_api) + list(rarity_saved) + list(rarity_local) + fallback_rarities:
            key = str(r).strip()
            if not key or key.lower() in seen:
                continue
            seen.add(key.lower())
            rarity_list.append(key)

        self.after(0, self._render_languages, lang_list)
        self.after(0, self._render_rarities, rarity_list)
        self.after(
            0,
            self.log,
            f"Filtri dinamici: {len(lang_list)} lingue, {len(rarity_list)} rarità.",
            "info",
        )

    def _render_filter_checkboxes(self, parent, values, saved, var_dict_attr, spare_slots=2):
        """Checkbox dinamiche a flusso: wrap + scroll verticale nello spazio disponibile."""
        for widget in parent.winfo_children():
            widget.destroy()
        var_dict = {}
        setattr(self, var_dict_attr, var_dict)

        outer = ttk.Frame(parent)
        outer.pack(fill=tk.BOTH, expand=True)

        canvas = tk.Canvas(outer, highlightthickness=0, bg="#1E1E2E", height=56)
        vscroll = ttk.Scrollbar(outer, orient=tk.VERTICAL, command=canvas.yview)
        canvas.configure(yscrollcommand=vscroll.set)
        vscroll.pack(side=tk.RIGHT, fill=tk.Y)
        canvas.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)

        flow = ttk.Frame(canvas)
        window_id = canvas.create_window((0, 0), window=flow, anchor="nw")

        chips = []
        for val in values:
            default_on = (val in saved) if saved else True
            var = tk.BooleanVar(value=default_on)
            var_dict[val] = var
            # Etichetta leggibile (niente troncamento a 6 char che rendeva inutili le rarità)
            label = val if len(val) <= 22 else (val[:20] + "…")
            btn = ttk.Checkbutton(flow, text=label, variable=var)
            chips.append(btn)
        for _ in range(spare_slots):
            chips.append(ttk.Label(flow, text="·", foreground="#585B70"))

        def _reflow(_event=None):
            width = max(int(canvas.winfo_width()), 120)
            canvas.itemconfigure(window_id, width=width)
            x = y = row_h = 0
            pad_x, pad_y = 4, 2
            for chip in chips:
                chip.update_idletasks()
                w = chip.winfo_reqwidth()
                h = chip.winfo_reqheight()
                if x > 0 and x + w + pad_x > width:
                    x = 0
                    y += row_h + pad_y
                    row_h = 0
                chip.place(x=x, y=y)
                x += w + pad_x
                row_h = max(row_h, h)
            total_h = y + row_h + 2
            flow.configure(width=width, height=max(total_h, 1))
            canvas.configure(scrollregion=(0, 0, width, total_h))
            # Altezza canvas: usa lo spazio, con scroll se serve
            max_h = 96
            canvas.configure(height=min(max(total_h, 28), max_h))

        flow.bind("<Configure>", lambda e: canvas.configure(scrollregion=canvas.bbox("all")))
        canvas.bind("<Configure>", _reflow)

        def _on_mousewheel(event):
            delta = -1 if event.delta > 0 else 1
            if hasattr(event, "num") and event.num in (4, 5):
                delta = -1 if event.num == 4 else 1
            canvas.yview_scroll(delta, "units")

        canvas.bind("<Enter>", lambda e: canvas.bind_all("<MouseWheel>", _on_mousewheel))
        canvas.bind("<Leave>", lambda e: canvas.unbind_all("<MouseWheel>"))
        parent.after(10, _reflow)

    def _render_languages(self, lang_list):
        if not hasattr(self, "search_lang_frame"):
            return
        game_cfg = self._game_config_section()
        saved = game_cfg.get("langs") or self.config_data.get("langs") or list(lang_list)
        self._render_filter_checkboxes(
            self.search_lang_frame, lang_list, saved, "search_lang_vars", spare_slots=2
        )

    def _render_rarities(self, rarity_list):
        if not hasattr(self, "search_rarity_frame"):
            return
        game_cfg = self._game_config_section()
        saved = game_cfg.get("rarities") or self.config_data.get("rarities") or list(rarity_list)
        self._render_filter_checkboxes(
            self.search_rarity_frame, rarity_list, saved, "search_rarity_vars", spare_slots=2
        )

    # ==========================================
    # LOGICA CATALOGO
    # ==========================================
    def _load_local_config(self):
        """Carica preferenze UI (lingue/ricerca). La visibilità espansioni arriva dal DB."""
        self.config_data = {}
        try:
            if os.path.exists(self.config_file):
                with open(self.config_file, "r") as f:
                    self.config_data = json.load(f)
        except Exception:
            self.config_data = {}
        # Fallback legacy da config.json finché il DB non risponde
        self.excluded_expansions = set(self.config_data.get("excluded_expansions", []))

    def _sync_hidden_from_db(self, game_id: int):
        """Allinea excluded_expansions al flag hidden del DB locale (fonte di verità)."""
        try:
            hidden = db_manager.get_hidden_expansion_ids(game_id)
            if hidden or db_manager.get_synced_expansion_ids(game_id):
                self.excluded_expansions = set(hidden)
                self._save_local_config("excluded_expansions", list(self.excluded_expansions))
        except Exception as e:
            self.log(f"Visibilità DB non disponibile, uso config locale: {e}", "wait")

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
        game_id = self.game_id
        try:
            meta_report, all_exps, new_exps = refresh_game_meta(game_id)
        except Exception as e:
            self.after(0, lambda: self.exp_tree.insert('', tk.END, text=f"Errore sync meta: {e}"))
            return

        if not all_exps:
            self.after(0, lambda: self.exp_tree.insert('', tk.END, text="Errore nel caricamento espansioni!"))
            return
            
        for e in all_exps:
            e["name"] = self.format_expansion_name(e.get("name", "Sconosciuta"))
            
        self.all_expansions = all_exps
        self._sync_hidden_from_db(game_id)
        self.after(0, self._render_expansions)
        self.after(
            0,
            self.log,
            f"Lista espansioni: {meta_report.get('expansions_total', len(all_exps))} "
            f"(nuove vs JSON: {meta_report.get('new_vs_json', 0)}; "
            f"senza blueprints: {meta_report.get('unsynced_blueprints', 0)}).",
            "info",
        )

        # One Piece: auto-sync blueprints delle nuove (catalogo piccolo).
        # Pokémon: NON sync di massa — blueprints alla ricerca prezzi sul set.
        if game_id != GAME_POKEMON and new_exps:
            exp_ids = [e["id"] for e in new_exps]
            self.after(
                0,
                lambda: self.btn_sync_db.config(
                    state=tk.DISABLED,
                    text=f"Auto-Sync di {len(new_exps)} nuove espansioni...",
                ),
            )
            self._run_sync_db_cards(game_id, exp_ids, background=True)
        elif game_id == GAME_POKEMON:
            self.after(
                0,
                self.log,
                "Pokémon: catalogo carte on-demand (alla ricerca sull'espansione).",
                "system",
            )

    def _render_expansions(self):
        for item in self.exp_tree.get_children():
            self.exp_tree.delete(item)
            
        active_list = [e for e in self.all_expansions if e["id"] not in self.excluded_expansions]
        excluded_list = [e for e in self.all_expansions if e["id"] in self.excluded_expansions]
        
        active_list.sort(key=lambda x: x["name"])
        excluded_list.sort(key=lambda x: x["name"])

        self.exp_tree.insert(
            '', tk.END, iid="__hdr_active",
            text=f"▸ Attive ({len(active_list)}) — in scansione",
            tags=("section",),
        )
        for e in active_list:
            self.exp_tree.insert('', tk.END, iid=str(e["id"]), text=e["name"], tags=("active",))

        self.exp_tree.insert(
            '', tk.END, iid="__hdr_hidden",
            text=f"▸ Nascoste ({len(excluded_list)}) — grigio, in fondo",
            tags=("section",),
        )
        for e in excluded_list:
            self.exp_tree.insert('', tk.END, iid=str(e["id"]), text=e["name"], tags=("excluded",))
            
        if hasattr(self, 'search_exp_listbox'):
            self.refresh_search_expansions_list()

    def toggle_exclude_expansion(self, event):
        item_id = self.exp_tree.identify_row(event.y)
        if not item_id or item_id.startswith("__hdr_"):
            return
        try:
            item_id_int = int(item_id)
        except ValueError:
            return
        
        is_hidden = item_id_int not in self.excluded_expansions
        if is_hidden:
            self.excluded_expansions.add(item_id_int)
        else:
            self.excluded_expansions.remove(item_id_int)
            
        game_id = self.game_id
        threading.Thread(target=db_manager.set_expansion_visibility, args=(game_id, item_id_int, is_hidden), daemon=True).start()
        self._save_local_config("excluded_expansions", list(self.excluded_expansions))
        self._render_expansions()
        name = next((e["name"] for e in self.all_expansions if e["id"] == item_id_int), str(item_id_int))
        self.log(f"Espansione «{name}» → {'nascosta' if is_hidden else 'attiva'}.", "info")

    def check_expansions(self):
        game_id = self.game_id
        self.btn_check_expansions.config(state=tk.DISABLED)
        self.log("Aggiornamento database catalogo in corso...", "scan")
        threading.Thread(target=self._run_check_expansions, args=(game_id,), daemon=True).start()

    def _run_check_expansions(self, game_id):
        from catalog_sync import perform_global_catalog_sync
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)
        try:
            # Pokémon: force_update_all non scarica tutti i blueprints (vedi catalog_sync)
            report = loop.run_until_complete(
                perform_global_catalog_sync(game_id, force_update_all=(game_id != GAME_POKEMON))
            )
            new_exps = report.get("new_exps", [])
            updated_exps = report.get("updated_exps", [])

            if report.get("skipped_full_blueprint_sync"):
                meta = report.get("meta") or {}
                self.after(
                    0,
                    self.log,
                    f"Pokémon meta ok: {meta.get('expansions_total', '?')} espansioni in lista. "
                    "Niente sync carte di massa — usa Ricerca sul set.",
                    "system",
                )
            elif not new_exps and not updated_exps:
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
        if self.game_id == GAME_POKEMON:
            messagebox.showinfo(
                "Pokémon",
                "Con ~863 espansioni non sincronizziamo tutte le carte in blocco.\n\n"
                "Apri Ricerca, seleziona le espansioni e avvia: "
                "i blueprints di quel set si aggiornano al volo.",
            )
            return
        self.btn_sync_db.config(state=tk.DISABLED, text="Sincronizzazione in corso...")
        threading.Thread(target=self._run_full_sync_thread, daemon=True).start()

    def _run_full_sync_thread(self):
        game_id = self.game_id
        sync_label = "Aggiorna carte mancanti (Sync)"
        try:
            synced_ids = db_manager.get_synced_expansion_ids(game_id)
            all_exps, new_exps = check_new_expansions(game_id, synced_ids)
            
            if not new_exps:
                self.after(0, self.log, "Il database è già sincronizzato con le API.", "info")
                self.after(0, lambda: self.btn_sync_db.config(state=tk.NORMAL, text=sync_label))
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
            self.after(0, lambda: self.btn_sync_db.config(state=tk.NORMAL, text=sync_label))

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
                self.after(
                    0,
                    lambda: self.btn_sync_db.config(
                        state=tk.NORMAL, text="Aggiorna carte mancanti (Sync)"
                    ),
                )

    def _init_ricerca_section(self):
        frame = tk.Frame(self.main_area, bg="#1E1E2E")
        self.sections["ricerca"] = frame
        
        # Load config
        self.config_data = {}
        if os.path.exists(self.config_file):
            try:
                with open(self.config_file, "r") as f:
                    self.config_data = json.load(f)
            except Exception:
                pass
            
        self.deals_metadata = {}
        self.current_selected_deal = None

        # Header: titolo + AVVIA compatto (non a tutta larghezza)
        header = tk.Frame(frame, bg="#1E1E2E")
        header.pack(fill=tk.X, padx=20, pady=(12, 4))
        ttk.Label(header, text="🔍 Ricerca", style="Title.TLabel").pack(side=tk.LEFT)
        self.lbl_search_status = ttk.Label(header, text="Seleziona le espansioni, poi avvia.", style="Small.TLabel")
        self.lbl_search_status.pack(side=tk.LEFT, padx=(16, 0))
        self.btn_run_search = ttk.Button(
            header,
            text=self.BTN_AVVIA_IDLE,
            command=self.start_test,
            style="Avvia.TButton",
        )
        self.btn_run_search.pack(side=tk.RIGHT)

        # --- Pannello Superiore: filtri (sinistra) + lista espansioni ampia (destra) ---
        top_pane = tk.Frame(frame, bg="#1E1E2E")
        top_pane.pack(fill=tk.BOTH, padx=20, pady=6)
        top_pane.columnconfigure(0, weight=3, minsize=420)
        top_pane.columnconfigure(1, weight=2, minsize=320)
        top_pane.rowconfigure(0, weight=1)

        param_frame = ttk.LabelFrame(top_pane, text="Filtri locali", padding=12)
        param_frame.grid(row=0, column=0, sticky="nsew", padx=(0, 10))
        
        r0 = ttk.Frame(param_frame); r0.pack(fill=tk.X, pady=3)
        ttk.Label(r0, text="Prezzo Min:").pack(side=tk.LEFT, padx=2)
        self.entry_pmin = ttk.Entry(r0, width=6); self.entry_pmin.insert(0, str(self.config_data.get("pmin", 1.0))); self.entry_pmin.pack(side=tk.LEFT, padx=2)
        ttk.Label(r0, text="Max:").pack(side=tk.LEFT, padx=(10, 2))
        self.entry_pmax = ttk.Entry(r0, width=6); self.entry_pmax.insert(0, str(self.config_data.get("pmax", 1000.0))); self.entry_pmax.pack(side=tk.LEFT, padx=2)
        ttk.Label(r0, text="Diff Min (€):").pack(side=tk.LEFT, padx=(10, 2))
        self.entry_dmin = ttk.Entry(r0, width=6); self.entry_dmin.insert(0, str(self.config_data.get("dmin", 2.0))); self.entry_dmin.pack(side=tk.LEFT, padx=2)
        ttk.Label(r0, text="Diff (%):").pack(side=tk.LEFT, padx=(10, 2))
        self.entry_dpmin = ttk.Entry(r0, width=6); self.entry_dpmin.insert(0, str(self.config_data.get("dpmin", 25.0))); self.entry_dpmin.pack(side=tk.LEFT, padx=2)

        r1 = ttk.Frame(param_frame); r1.pack(fill=tk.X, pady=3)
        ttk.Label(r1, text="Lingue:").pack(side=tk.LEFT, padx=2)
        self.search_lang_frame = ttk.Frame(r1)
        self.search_lang_frame.pack(side=tk.LEFT)
        self.search_lang_vars = {}
        ttk.Label(self.search_lang_frame, text="Caricamento...").pack(side=tk.LEFT, padx=3)
            
        self.var_zero = tk.BooleanVar(value=bool(self.config_data.get("zero_only", False)))
        ttk.Checkbutton(
            r1,
            text="Solo CardTrader Zero",
            variable=self.var_zero,
            onvalue=True,
            offvalue=False,
        ).pack(side=tk.LEFT, padx=12)
        self.var_exc_grad = tk.BooleanVar(value=self.config_data.get("exclude_graded", False))
        ttk.Checkbutton(r1, text="No Gradate", variable=self.var_exc_grad).pack(side=tk.LEFT, padx=5)

        r2 = ttk.Frame(param_frame)
        r2.pack(fill=tk.BOTH, expand=False, pady=3)
        ttk.Label(r2, text="Rarità:").pack(side=tk.LEFT, padx=2, anchor="n", pady=4)
        self.search_rarity_frame = ttk.Frame(r2)
        self.search_rarity_frame.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        self.search_rarity_vars = {}
        ttk.Label(self.search_rarity_frame, text="Caricamento...").pack(side=tk.LEFT, padx=3)

        # Filtri Pokémon: reverse holo / first edition (stesso sniper, gruppi prezzo separati)
        game_cfg = self._game_config_section()
        self.var_reverse_mode = tk.StringVar(value=game_cfg.get("reverse_mode", "all"))
        self.var_first_edition_mode = tk.StringVar(
            value=game_cfg.get("first_edition_mode", "all")
        )
        if self.game_id == GAME_POKEMON:
            r_poke = ttk.Frame(param_frame)
            r_poke.pack(fill=tk.X, pady=3)
            ttk.Label(r_poke, text="Reverse:").pack(side=tk.LEFT, padx=2)
            for label, val in (("Tutti", "all"), ("Solo R", "only"), ("No R", "exclude")):
                ttk.Radiobutton(
                    r_poke, text=label, value=val, variable=self.var_reverse_mode
                ).pack(side=tk.LEFT, padx=2)
            ttk.Label(r_poke, text="1st Ed:").pack(side=tk.LEFT, padx=(12, 2))
            for label, val in (("Tutti", "all"), ("Solo 1st", "only"), ("No 1st", "exclude")):
                ttk.Radiobutton(
                    r_poke, text=label, value=val, variable=self.var_first_edition_mode
                ).pack(side=tk.LEFT, padx=2)

        r3 = ttk.Frame(param_frame); r3.pack(fill=tk.X, pady=3)
        ttk.Label(r3, text="Sped T1 (<20€):").pack(side=tk.LEFT, padx=2)
        self.entry_st1 = ttk.Entry(r3, width=5); self.entry_st1.insert(0, str(self.config_data.get("shipping_tier1", 3.60))); self.entry_st1.pack(side=tk.LEFT, padx=2)
        ttk.Label(r3, text="T2 (20-100€):").pack(side=tk.LEFT, padx=(10, 2))
        self.entry_st2 = ttk.Entry(r3, width=5); self.entry_st2.insert(0, str(self.config_data.get("shipping_tier2", 7.90))); self.entry_st2.pack(side=tk.LEFT, padx=2)
        ttk.Label(r3, text="T3 (>100€):").pack(side=tk.LEFT, padx=(10, 2))
        self.entry_st3 = ttk.Entry(r3, width=5); self.entry_st3.insert(0, str(self.config_data.get("shipping_tier3", 16.60))); self.entry_st3.pack(side=tk.LEFT, padx=2)

        # Lista espansioni più alta e leggibile
        exp_frame = ttk.LabelFrame(top_pane, text="Espansioni da scansionare", padding=10)
        exp_frame.grid(row=0, column=1, sticky="nsew")
        exp_hint = ttk.Label(exp_frame, text="Ctrl/Shift + click per multi-selezione", style="Small.TLabel")
        exp_hint.pack(anchor=tk.W, pady=(0, 4))
        exp_list_wrap = tk.Frame(exp_frame, bg="#11111B")
        exp_list_wrap.pack(fill=tk.BOTH, expand=True)
        self.search_exp_listbox = tk.Listbox(
            exp_list_wrap,
            selectmode=tk.EXTENDED,
            width=42,
            height=16,
            bg="#11111B",
            fg="#CDD6F4",
            selectbackground="#45475A",
            selectforeground="#FFFFFF",
            activestyle="none",
            relief=tk.FLAT,
            highlightthickness=0,
            font=("Segoe UI", 10),
            exportselection=False,
        )
        exp_list_scroll = ttk.Scrollbar(exp_list_wrap, orient=tk.VERTICAL, command=self.search_exp_listbox.yview)
        self.search_exp_listbox.configure(yscrollcommand=exp_list_scroll.set)
        self.search_exp_listbox.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        exp_list_scroll.pack(side=tk.RIGHT, fill=tk.Y)

        # --- Risultati + anteprima ---
        bottom_pane = tk.Frame(frame, bg="#1E1E2E")
        bottom_pane.pack(fill=tk.BOTH, expand=True, padx=20, pady=(4, 12))

        tree_frame = tk.Frame(bottom_pane, bg="#1E1E2E")
        tree_frame.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        cols = ("blueprint", "card_name", "lang", "price1", "price2", "diff_abs", "diff_pct", "url", "coll_num")
        self.tree = ttk.Treeview(tree_frame, columns=cols, show='headings')
        
        self.tree.heading("blueprint", text="Blueprint", command=lambda: self.sort_column("blueprint", False))
        self.tree.heading("card_name", text="Nome Carta", command=lambda: self.sort_column("card_name", False))
        self.tree.heading("lang", text="Lang", command=lambda: self.sort_column("lang", False))
        self.tree.heading("price1", text="Min listino (€)", command=lambda: self.sort_column("price1", False))
        self.tree.heading("price2", text="P2 listino (€)", command=lambda: self.sort_column("price2", False))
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

        action_frame = tk.Frame(bottom_pane, bg="#1E1E2E", width=250)
        action_frame.pack(side=tk.RIGHT, fill=tk.Y, padx=(10, 0))
        action_frame.pack_propagate(False)
        
        mkm_frame = ttk.LabelFrame(action_frame, text="Cardmarket", padding=8)
        mkm_frame.pack(fill=tk.X, pady=(0, 10))
        self.btn_mkm_view = ttk.Button(
            mkm_frame, text="Vedi su MKM", command=self.open_mkm_page, state=tk.DISABLED
        )
        self.btn_mkm_view.pack(fill=tk.X, pady=2)
        self.lbl_mkm_info = ttk.Label(mkm_frame, text="", font=("Segoe UI", 9, "italic"))
        self.lbl_mkm_info.pack(pady=2)

        self.lbl_image = tk.Label(
            action_frame,
            text="Seleziona carta",
            bg="#11111B",
            fg="#BAC2DE",
            bd=1,
            relief="groove",
            anchor=tk.CENTER,
        )
        self.lbl_image.pack(fill=tk.BOTH, expand=True, pady=5)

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
            game_updates = {
                "langs": langs,
                "rarities": rarities,
                "reverse_mode": getattr(self, "var_reverse_mode", tk.StringVar(value="all")).get(),
                "first_edition_mode": getattr(
                    self, "var_first_edition_mode", tk.StringVar(value="all")
                ).get(),
            }
            self._save_game_config_keys(game_updates)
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
        reverse_mode = getattr(self, "var_reverse_mode", tk.StringVar(value="all")).get()
        first_edition_mode = getattr(
            self, "var_first_edition_mode", tk.StringVar(value="all")
        ).get()
        
        self.btn_run_search.config(text=self.BTN_AVVIA_BUSY, state=tk.DISABLED)
        if hasattr(self, "lbl_search_status"):
            self.lbl_search_status.config(text=f"In corso su {len(exp_ids)} espansioni…")
        
        for item in self.tree.get_children():
            self.tree.delete(item)
        self.deals_metadata.clear()
        self.current_selected_deal = None
        zero_only = bool(self.var_zero.get())
        self.log(
            f"Avvio ricerca su {len(exp_ids)} espansioni"
            f"{' · Solo CT Zero' if zero_only else ''}...",
            "scan",
        )

        threading.Thread(target=self._run_async_fetch_multi, args=(
            exp_ids, langs, rarities, p_min, p_max, d_min, dp_min, 
            zero_only, self.var_exc_grad.get(), t1, t2, t3,
            reverse_mode, first_edition_mode,
        ), daemon=True).start()

    def _run_async_fetch_multi(
        self,
        exp_ids,
        langs,
        rarities,
        p_min,
        p_max,
        d_min,
        dp_min,
        zero_only,
        exclude_graded,
        t1,
        t2,
        t3,
        reverse_mode="all",
        first_edition_mode="all",
    ):
        total = 0
        split_variants = self.game_id == GAME_POKEMON
        try:
            loop = asyncio.new_event_loop()
            asyncio.set_event_loop(loop)
            
            for index, exp_id in enumerate(exp_ids):
                self.after(0, self._set_search_progress, index + 1, len(exp_ids))
                # Blueprint/catalog refresh on-demand per espansione (modello Pokémon)
                exp_name = next(
                    (e.get("name") for e in getattr(self, "all_expansions", []) if e.get("id") == exp_id),
                    None,
                )
                blueprints_list = loop.run_until_complete(fetch_blueprints_for_expansion(exp_id))
                if blueprints_list:
                    db_manager.save_blueprints_batch(
                        self.game_id, exp_id, blueprints_list, expansion_name=exp_name
                    )
                blueprints_map = {str(bp["id"]): bp for bp in blueprints_list} if blueprints_list else {}
                
                data = loop.run_until_complete(fetch_expansion_products(exp_id))
                deals = analyze_products(
                    data,
                    blueprints_map,
                    langs,
                    rarities,
                    p_min,
                    p_max,
                    d_min,
                    dp_min,
                    zero_only,
                    shipping_t1=t1,
                    shipping_t2=t2,
                    shipping_t3=t3,
                    exclude_graded=exclude_graded,
                    split_variants=split_variants,
                    reverse_mode=reverse_mode,
                    first_edition_mode=first_edition_mode,
                )
                # Live: aggiorna la tree espansione per espansione (niente attesa fine ciclo)
                batch = list(deals)
                total += len(batch)
                self.after(0, self._append_deals_live, batch, exp_id, index + 1, len(exp_ids), total)
            
            loop.close()
            self.after(0, self._on_fetch_complete, total)
        except Exception as e:
            self.after(0, self._on_fetch_error, str(e))

    def _append_deals_live(self, deals, exp_id, idx, total_exp, running_total):
        for d in deals:
            iid = self.tree.insert(
                "",
                tk.END,
                values=(
                    d["blueprint_id"],
                    d.get("card_name", "Sconosciuto"),
                    d.get("language_label") or d["language"].upper(),
                    f"{d['price1']}€",
                    f"{d['price2']}€",
                    f"{d['diff_abs']}€",
                    f"{d['diff_pct']}%",
                    d["url"],
                    d.get("card_number", ""),
                ),
            )
            self.deals_metadata[iid] = d
        self.log(
            f"Espansione {exp_id} [{idx}/{total_exp}]: +{len(deals)} deal (tot {running_total}).",
            "deal" if deals else "scan",
        )

    def _set_search_progress(self, idx, total_exp):
        self.btn_run_search.config(text=self.BTN_AVVIA_BUSY)
        if hasattr(self, "lbl_search_status"):
            self.lbl_search_status.config(text=f"Espansione {idx}/{total_exp}…")

    def _on_fetch_complete(self, total):
        self.btn_run_search.config(text=self.BTN_AVVIA_IDLE, state=tk.NORMAL)
        if hasattr(self, "lbl_search_status"):
            self.lbl_search_status.config(text=f"Completata — {total} risultati.")
        self.log(f"Ricerca completata: {total} risultati in tempo reale.", "info")

    def _on_fetch_error(self, err_msg):
        self.btn_run_search.config(text=self.BTN_AVVIA_IDLE, state=tk.NORMAL)
        if hasattr(self, "lbl_search_status"):
            self.lbl_search_status.config(text="Errore — riprova.")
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
        if not item_id:
            return
        item = self.tree.item(item_id)
        blueprint_id = item["values"][0]
        self.current_coll_num = item["values"][8]
        self.current_selected_deal = self.deals_metadata.get(item_id)

        self.btn_mkm_view.config(state=tk.NORMAL)
        self.lbl_mkm_info.config(text="")
        self.lbl_image.config(text="Caricamento...", image="")
        threading.Thread(
            target=self._fetch_and_show_image,
            args=(blueprint_id, self.current_selected_deal),
            daemon=True,
        ).start()

    def _resolve_mkm_ids(self) -> list[str]:
        """ID CardMarket da deal (blueprint sync) o SQLite locale — niente scrape."""
        deal = self.current_selected_deal or {}
        ids = deal.get("card_market_ids") or []
        if isinstance(ids, str):
            ids = [p.strip() for p in ids.split(",") if p.strip()]
        else:
            ids = [str(x).strip() for x in ids if x is not None and str(x).strip()]
        if ids:
            return ids
        bp = deal.get("blueprint_id") or getattr(self, "current_coll_num", None)
        # blueprint_id numerico dal deal; coll_num è collector number — usa focus tree
        try:
            item_id = self.tree.focus()
            if item_id:
                bp = self.tree.item(item_id)["values"][0]
        except Exception:
            pass
        if bp is None:
            return []
        return db_manager.get_cardmarket_ids(int(bp))

    def open_mkm_page(self):
        """Apre il browser su CardMarket con idProduct locale (click utente OK)."""
        ids = self._resolve_mkm_ids()
        if not ids:
            messagebox.showinfo(
                "CardMarket",
                "Nessun ID MKM per questa carta.\n\n"
                "Prova «Aggiorna database». Se resta vuoto, CardTrader "
                "non ha collegato un ID CardMarket a questo blueprint.",
            )
            return
        mkm_id = ids[0]
        mkm_path = MKM_GAME_PATH.get(self.game_id, "OnePiece")
        url = f"https://www.cardmarket.com/en/{mkm_path}/Products?idProduct={mkm_id}"
        self.lbl_mkm_info.config(text=f"idProduct={mkm_id}")
        webbrowser.open(url)

    def _fetch_and_show_image(self, blueprint_id, deal=None):
        """Anteprima in RAM: URL da path blueprint CT id (metodo storico), mai su disco."""
        try:
            full_url = resolve_card_image_url(deal)
            if not full_url:
                local_path = db_manager.get_local_image_url(int(blueprint_id))
                full_url = resolve_card_image_url({"image_url": local_path}) if local_path else ""
            if not full_url:
                url = f"https://api.cardtrader.com/api/v2/blueprints/{blueprint_id}"
                headers = {
                    "Authorization": f"Bearer {os.getenv('CARDTRADER_API_KEY')}",
                    "Accept": "application/json",
                }
                resp = httpx.get(url, headers=headers, timeout=10.0)
                resp.raise_for_status()
                full_url = resolve_card_image_url(resp.json())
            if full_url:
                if self.current_selected_deal:
                    self.current_selected_deal["img_url"] = full_url
                    self.current_selected_deal["image_url"] = full_url
                img_data = httpx.get(full_url, timeout=10.0, follow_redirects=True).content
                img = Image.open(BytesIO(img_data))
                img.thumbnail((230, 350))
                self.after(0, self._update_image, ImageTk.PhotoImage(img))
            else:
                self.after(0, self._update_image, None, "No Image")
        except Exception:
            self.after(0, self._update_image, None, "Errore immagine")

    def _update_image(self, photo, text=""):
        if photo:
            self.lbl_image.config(image=photo, text="")
            self.current_image = photo
        else:
            self.lbl_image.config(image="", text=text)

    def _back_to_game_select(self):
        self.destroy()
        GameLauncher().mainloop()


def main():
    """Entrypoint unico: scelta gioco → Master Dashboard."""
    GameLauncher().mainloop()


if __name__ == "__main__":
    main()
