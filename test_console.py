import tkinter as tk
from tkinter import ttk, messagebox
import threading
import asyncio
import sys
import webbrowser
import httpx
import os
import json
import re
from io import BytesIO
from PIL import Image, ImageTk
from dotenv import load_dotenv

load_dotenv()
API_KEY = os.getenv("CARDTRADER_API_KEY")

from engine_async import fetch_expansion_products, analyze_products, fetch_blueprints_for_expansion
from catalog_sync import check_new_expansions, sync_expansion_cards
import db_manager
from telegram_utils import notifier


CONFIG_FILE = "config.json"

class CardTraderTestConsole(tk.Tk):
    def __init__(self):
        super().__init__()

        self.title("Test Console CardTrader Bot")
        self.geometry("1100x800")
        
        self.config_data = self.load_config()
        self.deals_metadata = {}
        self.current_selected_deal = None
        
        # Load Telegram Icon
        self.tg_icon = None
        try:
            base_path = os.path.dirname(os.path.abspath(__file__))
            logo_path = os.path.join(base_path, "telegram_logo.png")
            tg_img = Image.open(logo_path)
            tg_img = tg_img.resize((20, 20), Image.Resampling.LANCZOS)
            self.tg_icon = ImageTk.PhotoImage(tg_img)
        except Exception as e:
            print("Errore caricamento icona Telegram:", e)

        # Frame Parametri
        param_frame = ttk.LabelFrame(self, text="Parametri di Ricerca")
        param_frame.pack(side=tk.TOP, fill=tk.X, padx=10, pady=5)

        # Riga 0: Prezzi e Differenze
        ttk.Label(param_frame, text="Prezzo Min (€):").grid(row=0, column=0, padx=5, pady=5, sticky=tk.W)
        self.entry_pmin = ttk.Entry(param_frame, width=10)
        self.entry_pmin.insert(0, str(self.config_data.get("pmin", 1.0)))
        self.entry_pmin.grid(row=0, column=1, padx=5, pady=5)

        ttk.Label(param_frame, text="Prezzo Max (€):").grid(row=0, column=2, padx=5, pady=5, sticky=tk.W)
        self.entry_pmax = ttk.Entry(param_frame, width=10)
        self.entry_pmax.insert(0, str(self.config_data.get("pmax", 1000.0)))
        self.entry_pmax.grid(row=0, column=3, padx=5, pady=5)

        ttk.Label(param_frame, text="Diff. Min Assoluta (€):").grid(row=0, column=4, padx=5, pady=5, sticky=tk.W)
        self.entry_dmin = ttk.Entry(param_frame, width=10)
        self.entry_dmin.insert(0, str(self.config_data.get("dmin", 2.0)))
        self.entry_dmin.grid(row=0, column=5, padx=5, pady=5)

        ttk.Label(param_frame, text="Diff. Percentuale (%):").grid(row=0, column=6, padx=5, pady=5, sticky=tk.W)
        self.entry_dpmin = ttk.Entry(param_frame, width=10)
        self.entry_dpmin.insert(0, str(self.config_data.get("dpmin", 25.0)))
        self.entry_dpmin.grid(row=0, column=7, padx=5, pady=5)

        # Riga 1: Lingue e CardTrader Zero
        lang_frame = ttk.Frame(param_frame)
        lang_frame.grid(row=1, column=0, columnspan=4, padx=5, pady=5, sticky=tk.W)
        ttk.Label(lang_frame, text="Lingue:").pack(side=tk.LEFT)
        self.lang_vars = {}
        for lang in ['en', 'jp', 'zh-CN', 'kr', 'fr']:
            is_checked = lang in self.config_data.get("langs", ['en', 'jp'])
            var = tk.BooleanVar(value=is_checked)
            self.lang_vars[lang] = var
            chk = ttk.Checkbutton(lang_frame, text=lang.upper(), variable=var)
            chk.pack(side=tk.LEFT, padx=3)

        self.var_zero = tk.BooleanVar(value=self.config_data.get("zero_only", False))
        ttk.Checkbutton(param_frame, text="Solo carte CardTrader Zero", variable=self.var_zero).grid(row=1, column=6, columnspan=1, padx=5, pady=5)
        
        self.var_exclude_graded = tk.BooleanVar(value=self.config_data.get("exclude_graded", False))
        ttk.Checkbutton(param_frame, text="Escludi Carte Gradate", variable=self.var_exclude_graded).grid(row=1, column=7, columnspan=1, padx=5, pady=5)

        # Riga 2: Rarità
        rarity_frame = ttk.Frame(param_frame)
        rarity_frame.grid(row=2, column=0, columnspan=8, padx=5, pady=5, sticky=tk.W)
        ttk.Label(rarity_frame, text="Rarità:").pack(side=tk.LEFT)
        self.rarity_vars = {}
        rarities_list = ['Common', 'Uncommon', 'Rare', 'Super Rare', 'Secret Rare', 'Alternate Art', 'Promo', 'Leader', 'Special', 'DON!!']
        saved_rarities = self.config_data.get("rarities", rarities_list)
        for r in rarities_list:
            var = tk.BooleanVar(value=(r in saved_rarities))
            self.rarity_vars[r] = var
            chk = ttk.Checkbutton(rarity_frame, text=r, variable=var)
            chk.pack(side=tk.LEFT, padx=3)

        # Riga 3: Spedizioni
        ship_frame = ttk.Frame(param_frame)
        ship_frame.grid(row=3, column=0, columnspan=8, padx=5, pady=5, sticky=tk.W)
        ttk.Label(ship_frame, text="Sped. T1 (<20€):").pack(side=tk.LEFT, padx=5)
        self.entry_t1 = ttk.Entry(ship_frame, width=6)
        self.entry_t1.insert(0, str(self.config_data.get("shipping_tier1", 3.60)))
        self.entry_t1.pack(side=tk.LEFT, padx=3)
        
        ttk.Label(ship_frame, text="T2 (20-100€):").pack(side=tk.LEFT, padx=5)
        self.entry_t2 = ttk.Entry(ship_frame, width=6)
        self.entry_t2.insert(0, str(self.config_data.get("shipping_tier2", 7.90)))
        self.entry_t2.pack(side=tk.LEFT, padx=3)
        
        ttk.Label(ship_frame, text="T3 (>100€):").pack(side=tk.LEFT, padx=5)
        self.entry_t3 = ttk.Entry(ship_frame, width=6)
        self.entry_t3.insert(0, str(self.config_data.get("shipping_tier3", 16.60)))
        self.entry_t3.pack(side=tk.LEFT, padx=3)

        # Espansioni Frame
        exp_frame = ttk.LabelFrame(self, text="Espansioni One Piece (Click sx: Seleziona, Cntrl+Click sx: Multi-Sel, Tasto dx: Escludi/Includi)")
        exp_frame.pack(side=tk.TOP, fill=tk.BOTH, expand=False, padx=10, pady=5)
        
        self.exp_tree = ttk.Treeview(exp_frame, columns=("name",), show='tree', height=6)
        exp_scroll = ttk.Scrollbar(exp_frame, orient=tk.VERTICAL, command=self.exp_tree.yview)
        self.exp_tree.configure(yscroll=exp_scroll.set)
        exp_scroll.pack(side=tk.RIGHT, fill=tk.Y)
        self.exp_tree.pack(side=tk.LEFT, fill=tk.BOTH, expand=True, padx=5, pady=5)
        
        self.exp_tree.tag_configure("excluded", foreground="#a0a0a0")
        self.exp_tree.tag_configure("active", foreground="#000000")
        
        # Binding del tasto destro (Button-3 su Windows, volendo anche Button-2 su Mac ma testiamo il 3)
        self.exp_tree.bind("<Button-3>", self.toggle_exclude_expansion)
        
        # Load extensions into tree
        self.all_expansions = []
        self.excluded_expansions = set(self.config_data.get("excluded_expansions", []))
        self.load_expansions_startup_thread()

        # Pulsante Avvia Test
        self.btn_run = ttk.Button(self, text="AVVIA RICERCA DI TEST SULLA SELEZIONE", command=self.start_test)
        self.btn_run.pack(side=tk.TOP, pady=(5, 2))
        
        self.btn_sync_db = ttk.Button(self, text="AGGIORNA DATABASE CARTE", command=self.sync_db_cards)
        self.btn_sync_db.pack(side=tk.TOP, pady=(0, 5))

        # Contenitore Centrale (Treeview + Immagine)
        main_frame = ttk.Frame(self)
        main_frame.pack(side=tk.BOTTOM, fill=tk.BOTH, expand=True, padx=10, pady=10)

        # Treeview (Deals)
        tree_frame = ttk.Frame(main_frame)
        tree_frame.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)

        cols = ("blueprint", "card_name", "lang", "price1", "price2", "diff_abs", "diff_pct", "url", "coll_num")
        self.tree = ttk.Treeview(tree_frame, columns=cols, show='headings')
        
        # Setup headings con funzione di sorting
        self.tree.heading("blueprint", text="Blueprint ID", command=lambda: self.sort_column("blueprint", False))
        self.tree.heading("card_name", text="Nome Carta", command=lambda: self.sort_column("card_name", False))
        self.tree.heading("lang", text="Lingua", command=lambda: self.sort_column("lang", False))
        self.tree.heading("price1", text="Prezzo Min (€)", command=lambda: self.sort_column("price1", False))
        self.tree.heading("price2", text="2° Prezzo (€)", command=lambda: self.sort_column("price2", False))
        self.tree.heading("diff_abs", text="Diff. (€)", command=lambda: self.sort_column("diff_abs", False))
        self.tree.heading("diff_pct", text="Conv. (%)", command=lambda: self.sort_column("diff_pct", False))

        self.tree.column("blueprint", width=80)
        self.tree.column("card_name", width=250)
        self.tree.column("lang", width=50)
        self.tree.column("price1", width=90)
        self.tree.column("price2", width=90)
        self.tree.column("diff_abs", width=80)
        self.tree.column("diff_pct", width=80)
        self.tree.column("url", width=0, stretch=tk.NO)
        self.tree.column("coll_num", width=0, stretch=tk.NO)

        scrollbar = ttk.Scrollbar(tree_frame, orient=tk.VERTICAL, command=self.tree.yview)
        self.tree.configure(yscroll=scrollbar.set)
        scrollbar.pack(side=tk.RIGHT, fill=tk.Y)
        self.tree.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)

        self.tree.bind("<Double-1>", self.on_double_click)
        self.tree.bind("<<TreeviewSelect>>", self.on_select)

        # Pannello Destra (Immagine + MKM)
        right_panel = ttk.Frame(main_frame)
        right_panel.pack(side=tk.RIGHT, fill=tk.Y, padx=(10,0))

        # MKM Controls
        mkm_frame = ttk.LabelFrame(right_panel, text="Cardmarket")
        mkm_frame.pack(fill=tk.X, pady=(0, 10))
        
        self.btn_mkm_view = ttk.Button(mkm_frame, text="Vedi su MKM", command=self.open_mkm_page, state=tk.DISABLED)
        self.btn_mkm_view.pack(fill=tk.X, padx=5, pady=2)
        
        self.btn_mkm_price = ttk.Button(mkm_frame, text="Anteprima Prezzo MKM", command=self.fetch_mkm_preview, state=tk.DISABLED)
        self.btn_mkm_price.pack(fill=tk.X, padx=5, pady=2)
        
        self.lbl_mkm_info = ttk.Label(mkm_frame, text="", font=("Segoe UI", 9, "italic"), justify=tk.LEFT)
        self.lbl_mkm_info.pack(pady=5, padx=5)

        self.lbl_image = ttk.Label(right_panel, text="Seleziona una carta", borderwidth=2, relief="groove")
        self.lbl_image.pack(pady=10)

        # Telegram Frame
        tg_frame = ttk.LabelFrame(right_panel, text="Telegram Sniper")
        tg_frame.pack(fill=tk.X, pady=10)
        
        self.btn_send_tg = ttk.Button(tg_frame, text=" PUBBLICA SU TELEGRAM", 
                                      image=self.tg_icon, compound=tk.LEFT,
                                      command=self.send_to_telegram, state=tk.DISABLED)
        self.btn_send_tg.pack(fill=tk.X, padx=5, pady=5)
        
        self.is_running = False

    def load_config(self):
        try:
            if os.path.exists(CONFIG_FILE):
                with open(CONFIG_FILE, "r") as f:
                    return json.load(f)
        except Exception as e:
            print("Errore lettura config:", e)
        return {}

    def save_config(self):
        try:
            p_min = float(self.entry_pmin.get())
            p_max = float(self.entry_pmax.get())
            d_min = float(self.entry_dmin.get())
            dp_min = float(self.entry_dpmin.get())
        except:
            p_min, p_max, d_min, dp_min = 1.0, 1000.0, 2.0, 25.0

        try:
            t1 = float(self.entry_t1.get())
            t2 = float(self.entry_t2.get())
            t3 = float(self.entry_t3.get())
        except:
            t1, t2, t3 = 3.60, 7.90, 16.60

        langs = [l for l, v in self.lang_vars.items() if v.get()]
        rarities = [r for r, v in self.rarity_vars.items() if v.get()]
        zero_only = self.var_zero.get()
        exclude_graded = self.var_exclude_graded.get()

        data = {
            "pmin": p_min,
            "pmax": p_max,
            "dmin": d_min,
            "dpmin": dp_min,
            "shipping_tier1": t1,
            "shipping_tier2": t2,
            "shipping_tier3": t3,
            "langs": langs,
            "rarities": rarities,
            "zero_only": zero_only,
            "exclude_graded": exclude_graded,
            "excluded_expansions": list(self.excluded_expansions)
        }
        try:
            with open(CONFIG_FILE, "w") as f:
                json.dump(data, f, indent=4)
        except Exception as e:
            print("Errore salvataggio config:", e)

    def format_expansion_name(self, name):
        # Trasforma "OP-01: Romance Dawn" in "OP01 - Romance Dawn"
        # Trasforma "ST-05: Starter Deck" in "ST05 - Starter Deck"
        match = re.match(r"^([A-Za-z]+)-?([0-9A-Za-z]+):\s*(.*)", name)
        if match:
            return f"{match.group(1).upper()}{match.group(2)} - {match.group(3)}"
        return name

    def load_expansions_startup_thread(self):
        self.exp_tree.insert('', tk.END, text="Sincronizzazione catalogo dal server in corso...")
        threading.Thread(target=self._run_startup_sync, daemon=True).start()

    def _run_startup_sync(self):
        # Recupera ID già sincronizzati su Firestore per evitare lavoro inutile
        synced_ids = db_manager.get_synced_expansion_ids(15)
        
        # check_new_expansions returns (all, new)
        all_exps, new_exps = check_new_expansions(15, synced_ids)  # 15 = One Piece
        
        if not all_exps:
            self.after(0, lambda: self.exp_tree.insert('', tk.END, text="Errore nel caricamento espansioni!"))
            return
            
        for e in all_exps:
            # Format display matching old logic
            e["name"] = self.format_expansion_name(e.get("name", "Sconosciuta"))
            
        self.all_expansions = all_exps
        self.after(0, self._render_expansions)
        
        if new_exps:
            exp_ids = [e["id"] for e in new_exps]
            self.after(0, lambda: self.btn_sync_db.config(state=tk.DISABLED, text=f"Auto-Sync di {len(new_exps)} nuove espansioni..."))
            self._run_sync_db_cards(exp_ids, background=True)

    def _render_expansions(self):
        for item in self.exp_tree.get_children():
            self.exp_tree.delete(item)
            
        # Oridiniamo: Attive e poi Escluse
        active_list = [e for e in self.all_expansions if e["id"] not in self.excluded_expansions]
        excluded_list = [e for e in self.all_expansions if e["id"] in self.excluded_expansions]
        
        active_list.sort(key=lambda x: x["name"])
        excluded_list.sort(key=lambda x: x["name"])
        
        for e in active_list:
            self.exp_tree.insert('', tk.END, iid=str(e["id"]), text=e["name"], tags=("active",))
        for e in excluded_list:
            self.exp_tree.insert('', tk.END, iid=str(e["id"]), text=e["name"], tags=("excluded",))

    def toggle_exclude_expansion(self, event):
        item_id = self.exp_tree.identify_row(event.y)
        if not item_id: return
        
        item_id_int = int(item_id)
        is_hidden = False
        if item_id_int in self.excluded_expansions:
            self.excluded_expansions.remove(item_id_int)
            is_hidden = False
        else:
            self.excluded_expansions.add(item_id_int)
            is_hidden = True
            
        # Sincronizza con Firestore per il Crawler
        threading.Thread(target=db_manager.set_expansion_visibility, args=(15, item_id_int, is_hidden), daemon=True).start()
        
        self.save_config()
        self._render_expansions()

    # Funzioni rimosse: la sync manuale sostituisce quella automatica con popup

    def sync_db_cards(self):
        if self.is_running: return
        
        # Non serve più selezionare nulla. Sincronizziamo tutto ciò che manca su Firebase.
        self.is_running = True
        self.btn_sync_db.config(state=tk.DISABLED, text="Fase 1: Verifica differenze con Firebase...")
        
        threading.Thread(target=self._run_full_sync_thread, daemon=True).start()

    def _run_full_sync_thread(self):
        try:
            # 1. Recupera cosa c'è su Firestore
            synced_ids = db_manager.get_synced_expansion_ids(15)
            
            # 2. Controlla cosa manca rispetto all'API
            all_exps, new_exps = check_new_expansions(15, synced_ids)
            
            if not new_exps:
                self.after(0, lambda: messagebox.showinfo("Info", "Il database è già aggiornato!"))
                self.is_running = False
                self.after(0, lambda: self.btn_sync_db.config(state=tk.NORMAL, text="AGGIORNA DATABASE CARTE"))
                return
            
            # 3. Aggiorna la lista interna
            for e in all_exps:
                e["name"] = self.format_expansion_name(e.get("name", "Sconosciuta"))
            self.all_expansions = all_exps
            self.after(0, self._render_expansions)
            
            # 4. Avvia il download effettivo dei blueprints
            exp_ids_to_sync = [e["id"] for e in new_exps]
            self.after(0, lambda: self.btn_sync_db.config(text=f"Fase 2: Sync {len(exp_ids_to_sync)} espansioni..."))
            self._run_sync_db_cards(exp_ids_to_sync)
            
        except Exception as e:
            self.after(0, lambda: messagebox.showerror("Errore", f"Sincronizzazione fallita: {e}"))
            self.is_running = False
            self.after(0, lambda: self.btn_sync_db.config(state=tk.NORMAL, text="AGGIORNA DATABASE CARTE"))

    def _run_sync_db_cards(self, exp_ids, background=False):
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)
        try:
            for exp_id in exp_ids:
                loop.run_until_complete(sync_expansion_cards(15, exp_id))
            if background:
                self.after(0, self._on_bg_sync_success)
            else:
                self.after(0, self._on_sync_success)
        except Exception as e:
            if background:
                self.after(0, self._on_bg_sync_error)
            else:
                self.after(0, self._on_sync_error, str(e))
        finally:
            loop.close()

    def _on_bg_sync_success(self):
        self.is_running = False
        self.btn_sync_db.config(state=tk.NORMAL, text="AGGIORNA DATABASE CARTE")
        print("Auto-sync background completato.")

    def _on_bg_sync_error(self):
        self.is_running = False
        self.btn_sync_db.config(state=tk.NORMAL, text="AGGIORNA DATABASE CARTE")
        print("Errore durante l'auto-sync background.")

    def _on_sync_success(self):
        self.is_running = False
        self.btn_sync_db.config(state=tk.NORMAL, text="AGGIORNA DATABASE CARTE")
        messagebox.showinfo("Completato", "Catalogo carte aggiornato con successo nel database!")

    def _on_sync_error(self, err):
        self.is_running = False
        self.btn_sync_db.config(state=tk.NORMAL, text="AGGIORNA DATABASE CARTE")
        messagebox.showerror("Errore", f"Errore durante l'aggiornamento:\n{err}")

    def sort_column(self, col, reverse):
        """Ordina la colonna del Treeview."""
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
        item = self.tree.item(item_id)
        # L'URL è l'ultimo elemento (indice 7)
        url = item['values'][7]
        if url:
            webbrowser.open(url)

    def on_select(self, event):
        item_id = self.tree.focus()
        if not item_id: return
        item = self.tree.item(item_id)
        blueprint_id = item['values'][0]
        self.current_coll_num = item['values'][8]
        
        # Recupera deal completo dai metadati
        self.current_selected_deal = self.deals_metadata.get(item_id)
        
        # Abilita pulsanti MKM e Telegram
        self.btn_mkm_view.config(state=tk.NORMAL)
        self.btn_mkm_price.config(state=tk.NORMAL)
        self.btn_send_tg.config(state=tk.NORMAL)
        self.lbl_mkm_info.config(text="")

        self.lbl_image.config(text="Caricamento immagine...", image='')
        threading.Thread(target=self._fetch_and_show_image, args=(blueprint_id,), daemon=True).start()

    def open_mkm_page(self):
        """Apre la pagina di ricerca MKM per il collector number."""
        if not self.current_coll_num: return
        url = f"https://www.cardmarket.com/en/OnePiece/Products/Search?searchString={self.current_coll_num}"
        webbrowser.open(url)

    def fetch_mkm_preview(self):
        """Tenta di estrapolare il prezzo da MKM via scraping veloce."""
        if not self.current_coll_num: return
        self.lbl_mkm_info.config(text="Recupero prezzi...")
        threading.Thread(target=self._mkm_scraping_thread, daemon=True).start()

    def _mkm_scraping_thread(self):
        try:
            # Step 1: Search to get the exact product page
            search_url = f"https://www.cardmarket.com/en/OnePiece/Products/Search?searchString={self.current_coll_num}"
            headers = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"}
            
            with httpx.Client(headers=headers, follow_redirects=True) as client:
                resp = client.get(search_url, timeout=10.0)
                # Se siamo già sulla pagina prodotto (redirect automatico) o dobbiamo cliccare il primo link
                html = resp.text
                
                # Cerchiamo i dati nella tabella "Price Guide"
                # Usiamo regex semplici per evitare dipendenze pesanti come BeautifulSoup
                def extract(label, html_content):
                    pattern = rf'<dt class="col-6 col-xl-5">{label}</dt>\s*<dd class="col-6 col-xl-7"><span>(.*?)</span>'
                    match = re.search(pattern, html_content)
                    return match.group(1).replace("&nbsp;", " ") if match else "N/D"

                low = extract("From", html)
                trend = extract("Price Trend", html)
                avg30 = extract("30-days average price", html)
                
                res_text = f"MKM Low: {low}\nTrend: {trend}\nAvg 30d: {avg30}"
                self.after(0, lambda: self.lbl_mkm_info.config(text=res_text))
        except Exception as e:
            self.after(0, lambda: self.lbl_mkm_info.config(text="Errore Scraping (Cloudflare?)"))

    def _fetch_and_show_image(self, blueprint_id):
        try:
            url = f"https://api.cardtrader.com/api/v2/blueprints/{blueprint_id}"
            headers = {"Authorization": f"Bearer {API_KEY}", "Accept": "application/json"}
            
            resp = httpx.get(url, headers=headers, timeout=10.0)
            resp.raise_for_status()
            data = resp.json()
            
            img_data = data.get("image") or {}
            img_path = img_data.get("url", "")
            if img_path:
                full_img_url = f"https://www.cardtrader.com{img_path}"
                # Salva l'URL immagine nel deal corrente se selezionato
                if self.current_selected_deal and str(self.current_selected_deal.get('blueprint_id')) == str(blueprint_id):
                    self.current_selected_deal['img_url'] = full_img_url
                
                img_resp = httpx.get(full_img_url, timeout=10.0)
                img_resp.raise_for_status()
                
                image_data = img_resp.content
                img = Image.open(BytesIO(image_data))
                img.thumbnail((230, 350)) # ridimensionamento
                
                photo = ImageTk.PhotoImage(img)
                self.after(0, self._update_image, photo)
            else:
                self.after(0, self._update_image, None, "Immagine non trovata")
        except Exception as e:
            print("Errore fetch immagine:", e)
            self.after(0, self._update_image, None, "Errore API immagine")

    def _update_image(self, photo, text=""):
        if photo:
            self.lbl_image.config(image=photo, text="")
            self.current_image = photo # hold reference
        else:
            self.lbl_image.config(image='', text=text)

    def start_test(self):
        if self.is_running: return
        
        self.save_config()
        
        try:
            p_min = float(self.entry_pmin.get())
            p_max = float(self.entry_pmax.get())
            d_min = float(self.entry_dmin.get())
            dp_min = float(self.entry_dpmin.get())
            t1 = float(self.entry_t1.get())
            t2 = float(self.entry_t2.get())
            t3 = float(self.entry_t3.get())
        except ValueError:
            messagebox.showerror("Errore", "Verifica che tutti i campi numerici siano validi.")
            return

        selected_langs = [l for l, v in self.lang_vars.items() if v.get()]
        if not selected_langs:
            messagebox.showerror("Errore", "Seleziona almeno una lingua.")
            return
            
        selected_rarities = [r for r, v in self.rarity_vars.items() if v.get()]
        zero_only = self.var_zero.get()
        exclude_graded = self.var_exclude_graded.get()

        selected_iids = self.exp_tree.selection()
        if not selected_iids:
            messagebox.showerror("Errore", "Seleziona almeno un'espansione dalla lista.")
            return
            
        exp_ids = [int(i) for i in selected_iids]

        self.is_running = True
        self.btn_run.config(text=f"RICERCA IN CORSO ({len(exp_ids)} espansioni)...", state=tk.DISABLED)

        # Pulisce i risultati vecchi
        for item in self.tree.get_children():
            self.tree.delete(item)
        self.deals_metadata.clear()
        self.current_selected_deal = None
        self.btn_send_tg.config(state=tk.DISABLED)

        # Avvio in un thread separato
        threading.Thread(target=self._run_async_fetch_multi, args=(
            exp_ids, selected_langs, selected_rarities, p_min, p_max, d_min, dp_min, zero_only, exclude_graded, t1, t2, t3
        ), daemon=True).start()

    def _run_async_fetch_multi(self, exp_ids, langs, rarities, p_min, p_max, d_min, dp_min, zero_only, exclude_graded, t1, t2, t3):
        all_deals = []
        try:
            # Nuovo event loop asincrono per questo thread
            loop = asyncio.new_event_loop()
            asyncio.set_event_loop(loop)
            
            for index, exp_id in enumerate(exp_ids):
                self.after(0, lambda idx=index: self.btn_run.config(text=f"RICERCA IN CORSO ({idx+1}/{len(exp_ids)})..."))
                
                # Fetch blueprints (sfruttano limitatore engine_async)
                blueprints_list = loop.run_until_complete(fetch_blueprints_for_expansion(exp_id))
                blueprints_map = {str(bp["id"]): bp for bp in blueprints_list} if blueprints_list else {}
                
                # Fetch market products
                data = loop.run_until_complete(fetch_expansion_products(exp_id))
                
                # Analyze deals
                deals = analyze_products(data, blueprints_map, langs, rarities, p_min, p_max, d_min, dp_min, zero_only, 
                                         shipping_t1=t1, shipping_t2=t2, shipping_t3=t3, exclude_graded=exclude_graded)
                all_deals.extend(deals)
            
            loop.close()
            self.after(0, self._on_fetch_success, all_deals)
        except Exception as e:
            self.after(0, self._on_fetch_error, str(e))

    def _on_fetch_success(self, deals):
        self.is_running = False
        self.btn_run.config(text="AVVIA RICERCA DI TEST SULLA SELEZIONE", state=tk.NORMAL)
        
        for d in deals:
            iid = self.tree.insert('', tk.END, values=(
                d['blueprint_id'],
                d.get('card_name', 'Sconosciuto'),
                d['language'].upper(),
                f"{d['price1']}€",
                f"{d['price2']}€",
                f"{d['diff_abs']}€",
                f"{d['diff_pct']}%",
                d['url'],
                d.get('card_number', '')
            ))
            self.deals_metadata[iid] = d
        messagebox.showinfo("Completato", f"Ricerca terminata! Trovati {len(deals)} potenziali affari.")

    def send_to_telegram(self):
        """Invia manualmente il deal selezionato a Telegram."""
        if not self.current_selected_deal:
            return
        
        deal = self.current_selected_deal
        
        # Prepariamo i dati per il notifier
        alert_data = {
            "name": deal.get('card_name', 'Sconosciuto'),
            "p1": deal.get('price1', 0),
            "p2": deal.get('price2', 0),
            "diff_pct": deal.get('diff_pct', 0),
            "diff_abs": deal.get('diff_abs', 0),
            "url": deal.get('url', ''),
            "img_url": deal.get('img_url', ''), # Caricato via _fetch_and_show_image
            "language": deal.get('language', '??'),
            "card_number": deal.get('card_number', '')
        }
        
        self.btn_send_tg.config(state=tk.DISABLED, text=" INVIO IN CORSO...")
        threading.Thread(target=self._run_send_tg, args=(alert_data,), daemon=True).start()

    def _run_send_tg(self, alert_data):
        try:
            success = asyncio.run(notifier.send_card_alert(alert_data))
            if success:
                self.after(0, lambda: messagebox.showinfo("Telegram", "Segnalazione inviata con successo!"))
            else:
                self.after(0, lambda: messagebox.showerror("Telegram", "Errore nell'invio della segnalazione."))
        except Exception as e:
            self.after(0, lambda: messagebox.showerror("Errore", f"Errore critico Telegram: {e}"))
        finally:
            self.after(0, lambda: self.btn_send_tg.config(state=tk.NORMAL, text=" PUBBLICA SU TELEGRAM"))

    def _on_fetch_error(self, err_msg):
        self.is_running = False
        self.btn_run.config(text="AVVIA RICERCA DI TEST SULLA SELEZIONE", state=tk.NORMAL)
        messagebox.showerror("Errore API", f"Si è verificato un errore:\n{err_msg}")

if __name__ == "__main__":
    app = CardTraderTestConsole()
    app.mainloop()
