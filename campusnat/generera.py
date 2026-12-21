"""Gör om modellen till konfigurationsfiler och en adressplan.

Mallarna i `mallar/` får färdiga värden från modellen och innehåller
ingen adresslogik. En mall per roll och plattform.
"""
from __future__ import annotations

import ipaddress as ip
from pathlib import Path

from jinja2 import Environment, FileSystemLoader, StrictUndefined

from .modell import Enhet, Natverk

MALLAR = Path(__file__).resolve().parent / "mallar"
MALL_PER_ROLL = {
    ("core", "junos"): "core_junos.j2",
    ("dist", "ios"): "dist_ios.j2",
    ("access", "ios"): "access_ios.j2",
}


def konfigurationer(n: Natverk) -> dict[str, str]:
    """{filnamn: innehåll} för varje enhet i nätet."""
    # StrictUndefined gör att ett stavfel i en mall stoppar bygget i stället för att ge en tom rad.
    env = Environment(loader=FileSystemLoader(MALLAR), undefined=StrictUndefined,
                      trim_blocks=True, lstrip_blocks=True, keep_trailing_newline=True)
    gemensamt = {"n": n, "hantering_super": _hanteringens_supernat(n)}

    ut = {}
    for e in n.enheter.values():
        mall = env.get_template(MALL_PER_ROLL[(e.roll, e.plattform)])
        extra = {"gateway": n.enheter[e.upplank].hantering.ip} if e.roll == "access" else {}
        ut[f"{e.namn}.cfg"] = mall.render(e=e, **gemensamt, **extra)
    return ut


def adressplan(n: Natverk) -> str:
    """Adressplanen som Markdown, så att den går att läsa direkt på GitHub."""
    rader = [f"# Adressplan – {n.namn}", "", "Genererad från natverk.yaml.", ""]

    rader += _tabell("Byggnader och VLAN", ["Byggnad", "Distribution", "VLAN", "Namn", "Nät", "Gateway"], [
        rad for dist in n.med_roll("dist") for rad in _vlan_rader(n, dist)
    ])
    rader += _tabell("Enheter", ["Enhet", "Roll", "Plattform", "Loopback", "Hantering"], [
        [e.namn, e.roll, e.plattform, _ip(e.loopback), _ip(e.hantering)] for e in n.enheter.values()
    ])
    rader += _tabell("Länkar", ["Core", "Gränssnitt", "Distribution", "Gränssnitt", "Nät"], [
        [f"{n.core.namn} {lk.core_ip.ip}", lk.core_if, f"{lk.dist} {lk.dist_ip.ip}", lk.dist_if, str(lk.core_ip.network)]
        for lk in n.core.lankar
    ])
    rader += _tabell("Accessportar", ["Switch", "VLAN", "Portar"], [
        rad for acc in n.med_roll("access") for rad in _port_rader(acc)
    ])
    return "\n".join(rader).rstrip() + "\n"


def skriv(n: Natverk, ut: Path) -> list[Path]:
    """Skriv konfig/configs/*.cfg och konfig/ADRESSPLAN.md. Katalogen är en färdig Batfish-snapshot."""
    (ut / "configs").mkdir(parents=True, exist_ok=True)
    filer = {ut / "configs" / namn: text for namn, text in konfigurationer(n).items()}
    filer[ut / "ADRESSPLAN.md"] = adressplan(n)
    for sokvag, text in filer.items():
        sokvag.write_text(text, encoding="utf-8")
    return list(filer)


# ---------------------------------------------------------------- hjälpfunktioner

def _hanteringens_supernat(n: Natverk) -> str:
    """Hela hanteringsnätet som ett prefix, för SSH-filtret på core."""
    byggnader = [natt.supernet(new_prefix=16) for natt in n.hantering_natt.values()]
    return str(next(ip.collapse_addresses(byggnader)))


def _vlan_rader(n: Natverk, dist: Enhet) -> list[list[str]]:
    rader = [[dist.byggnad, dist.namn, str(s.vlan.id), s.vlan.namn + (" (isolerat)" if s.vlan.isolerad else ""),
              str(s.gateway.network), str(s.gateway.ip)] for s in dist.svi]
    rader.append([dist.byggnad, dist.namn, "99", "hantering", str(n.hantering_natt[dist.namn]), str(dist.hantering.ip)])
    return rader


def _port_rader(acc: Enhet) -> list[list[str]]:
    per_vlan: dict[str, list[int]] = {}
    for p in acc.portar:
        per_vlan.setdefault(p.vlan.namn if p.vlan else "ledig (avstängd)", []).append(p.nummer)
    return [[acc.namn, namn, _som_intervall(nummer)] for namn, nummer in per_vlan.items()]


def _tabell(rubrik: str, kolumner: list[str], rader: list[list[str]]) -> list[str]:
    ut = [f"## {rubrik}", "", "| " + " | ".join(kolumner) + " |", "|" + "---|" * len(kolumner)]
    ut += ["| " + " | ".join(r) + " |" for r in rader]
    return ut + [""]


def _som_intervall(nummer: list[int]) -> str:
    """[1, 2, 3, 7, 9, 10] blir '1–3, 7, 9–10'."""
    delar, start = [], nummer[0]
    for nu, nasta in zip(nummer, [*nummer[1:], None], strict=True):
        if nasta != nu + 1:
            delar.append(str(start) if start == nu else f"{start}–{nu}")
            start = nasta
    return ", ".join(delar)


def _ip(adress: ip.IPv4Interface | None) -> str:
    return str(adress.ip) if adress else "-"
