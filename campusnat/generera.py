"""Gör om modellen till konfigurationsfiler och en adressplan."""
from __future__ import annotations

import ipaddress as ip
from pathlib import Path

from jinja2 import Environment, FileSystemLoader, StrictUndefined

from .modell import Natverk

MALLAR = Path(__file__).resolve().parent / "mallar"
_MALL = {("core", "junos"): "core_junos.j2", ("dist", "ios"): "dist_ios.j2", ("access", "ios"): "access_ios.j2"}


def _miljo() -> Environment:
    return Environment(loader=FileSystemLoader(MALLAR), undefined=StrictUndefined,
                       trim_blocks=True, lstrip_blocks=True, keep_trailing_newline=True)


def konfigurationer(n: Natverk) -> dict[str, str]:
    """Returnerar {filnamn: innehåll} för alla enheter."""
    env = _miljo()
    hant_super = str(next(iter(ip.collapse_addresses([x.supernet(new_prefix=16) for x in n.hantering_natt.values()]))))
    ut = {}
    for e in n.enheter.values():
        extra = {}
        if e.roll == "access":
            extra["gateway"] = n.enheter[e.upplank].hantering.ip
        text = env.get_template(_MALL[(e.roll, e.plattform)]).render(e=e, n=n, hantering_super=hant_super, **extra)
        ut[f"{e.namn}.cfg"] = text
    return ut


def adressplan(n: Natverk) -> str:
    rad = [f"# Adressplan – {n.namn}", "", "Genererad från natverk.yaml.", ""]
    rad += ["## Byggnader och VLAN", "", "| Byggnad | Distribution | VLAN | Namn | Nät | Gateway |", "|---|---|---|---|---|---|"]
    for e in n.enheter.values():
        if e.roll != "dist":
            continue
        for s in e.svi:
            rad.append(f"| {e.byggnad} | {e.namn} | {s.vlan.id} | {s.vlan.namn}{' (isolerat)' if s.vlan.isolerad else ''} "
                       f"| {s.gateway.network} | {s.gateway.ip} |")
        rad.append(f"| {e.byggnad} | {e.namn} | 99 | hantering | {n.hantering_natt[e.namn]} | {e.hantering.ip} |")
    rad += ["", "## Enheter", "", "| Enhet | Roll | Plattform | Loopback | Hantering |", "|---|---|---|---|---|"]
    for e in n.enheter.values():
        rad.append(f"| {e.namn} | {e.roll} | {e.plattform} | {e.loopback.ip if e.loopback else '-'} "
                   f"| {e.hantering.ip if e.hantering else '-'} |")
    rad += ["", "## Länkar", "", "| Core | Gränssnitt | Distribution | Gränssnitt | Nät |", "|---|---|---|---|---|"]
    core = next(e for e in n.enheter.values() if e.roll == "core")
    for lk in core.lankar:
        rad.append(f"| {core.namn} {lk.core_ip.ip} | {lk.core_if} | {lk.dist} {lk.dist_ip.ip} | {lk.dist_if} | {lk.core_ip.network} |")
    rad += ["", "## Accessportar", "", "| Switch | VLAN | Portar |", "|---|---|---|"]
    for e in n.enheter.values():
        if e.roll != "access":
            continue
        per: dict[str, list[int]] = {}
        for p in e.portar:
            per.setdefault(p.vlan.namn if p.vlan else "ledig (avstängd)", []).append(p.nummer)
        for namn, nr in per.items():
            rad.append(f"| {e.namn} | {namn} | {_kort(nr)} |")
    return "\n".join(rad) + "\n"


def _kort(nr: list[int]) -> str:
    delar, start = [], nr[0]
    for a, b in zip(nr, nr[1:] + [None], strict=True):
        if b != a + 1:
            delar.append(f"{start}" if start == a else f"{start}–{a}")
            start = b
    return ", ".join(delar)


def skriv(n: Natverk, ut: Path) -> list[Path]:
    (ut / "configs").mkdir(parents=True, exist_ok=True)
    skrivna = []
    for namn, text in konfigurationer(n).items():
        p = ut / "configs" / namn
        p.write_text(text, encoding="utf-8")
        skrivna.append(p)
    p = ut / "ADRESSPLAN.md"
    p.write_text(adressplan(n), encoding="utf-8")
    skrivna.append(p)
    return skrivna
