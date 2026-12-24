#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
TMIDAS PRO — Entry point unificado
Inicia tudo: bridge Flask + GUI trading + Mesa OTC
Empacotado com PyInstaller em um único .exe
"""

import os
import sys
import pathlib

# ── Resolver caminhos dentro do bundle PyInstaller ───────────────────────────
if getattr(sys, 'frozen', False):
    # Rodando como .exe — arquivos estão em sys._MEIPASS
    BASE_DIR = pathlib.Path(sys._MEIPASS)
else:
    BASE_DIR = pathlib.Path(__file__).parent

# Adicionar BASE_DIR ao sys.path para que imports funcionem
if str(BASE_DIR) not in sys.path:
    sys.path.insert(0, str(BASE_DIR))

# Mudar cwd para BASE_DIR (resolve .env e outros arquivos relativos)
os.chdir(BASE_DIR)

# ── Carregar .env das credenciais ─────────────────────────────────────────────
_env_candidates = [
    BASE_DIR / ".env",
    pathlib.Path.home() / ".tmidas" / ".env",
    pathlib.Path("C:/TMIDAS/.env"),
]
for _env in _env_candidates:
    if _env.exists():
        try:
            from dotenv import load_dotenv
            load_dotenv(_env, override=False)
        except ImportError:
            # dotenv não instalado — ler manualmente
            for line in _env.read_text(encoding="utf-8").splitlines():
                line = line.strip()
                if line and not line.startswith("#") and "=" in line:
                    k, _, v = line.partition("=")
                    if k.strip() not in os.environ:
                        os.environ[k.strip()] = v.strip()
        break

# ── Iniciar a aplicação principal ─────────────────────────────────────────────
if __name__ == "__main__":
    try:
        import tmidas_gui
        app = tmidas_gui.TMIDASPro()
        app.run()
    except Exception as e:
        import tkinter as tk
        from tkinter import messagebox
        root = tk.Tk()
        root.withdraw()
        messagebox.showerror(
            "TMIDAS — Erro ao iniciar",
            f"Erro:\n\n{e}\n\n"
            "Verifique se o arquivo .env existe com suas credenciais Bitget."
        )
        root.destroy()
        sys.exit(1)
