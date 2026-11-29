"""
admin_console.py — DEPRECATO.

La UI unica è master_dashboard (GameLauncher → Dashboard / Catalogo / Ricerca).
Questo file resta solo come alias per non rompere vecchi script/shortcut.
"""

from master_dashboard import main

if __name__ == "__main__":
    print("[Deprecato] admin_console → avvio UI unica (master_dashboard).")
    main()
