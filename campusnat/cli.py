"""python -m campusnat bygg | kontrollera | diff"""
from __future__ import annotations

import argparse
import difflib
import sys
from pathlib import Path

from .generera import adressplan, konfigurationer, skriv
from .modell import ModellFel, las


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="campusnat", description="Campusnät som kod.")
    p.add_argument("kommando", choices=["bygg", "kontrollera", "diff"],
                   help="bygg: skriv konfig/. kontrollera: validera modellen. diff: visa vad som skulle ändras")
    p.add_argument("--modell", type=Path, default=Path("natverk.yaml"))
    p.add_argument("--ut", type=Path, default=Path("konfig"))
    a = p.parse_args(argv)
    try:
        n = las(a.modell)
    except ModellFel as e:
        print(f"Fel i {a.modell}: {e}", file=sys.stderr)
        return 1
    if a.kommando == "kontrollera":
        print(f"{a.modell}: OK, {len(n.enheter)} enheter, {len(n.vlan)} VLAN")
        return 0
    if a.kommando == "bygg":
        for f in skriv(n, a.ut):
            print(f)
        return 0
    nya = {f"configs/{k}": v for k, v in konfigurationer(n).items()} | {"ADRESSPLAN.md": adressplan(n)}
    andrat = 0
    for namn, text in sorted(nya.items()):
        gammal = (a.ut / namn).read_text(encoding="utf-8") if (a.ut / namn).exists() else ""
        if gammal != text:
            andrat += 1
            sys.stdout.writelines(difflib.unified_diff(gammal.splitlines(True), text.splitlines(True), f"a/{namn}", f"b/{namn}"))
    print(f"{andrat} filer skiljer sig", file=sys.stderr)
    return 3 if andrat else 0
