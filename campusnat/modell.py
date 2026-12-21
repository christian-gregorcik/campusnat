"""Läser natverk.yaml, kontrollerar den och räknar fram adressplanen.

Allt som går att räkna ut räknas ut här: länknät, gateway-adresser,
loopbacks, hanterings-IP och vilka portar som hamnar i vilket VLAN.
Mallarna får färdiga värden och innehåller ingen logik om adresser.
"""
from __future__ import annotations

import ipaddress as ip
import re
from dataclasses import dataclass, field
from pathlib import Path

import yaml

ROLLER = {"core", "dist", "access"}
PLATTFORMAR = {"core": {"junos"}, "dist": {"ios"}, "access": {"ios"}}
HANTERING_VLAN = 99
PARKERING_VLAN = 999
ACCESSPORTAR = 48
RESERVERADE_VLAN = {1, HANTERING_VLAN, PARKERING_VLAN}


class ModellFel(ValueError):
    pass


@dataclass
class Vlan:
    id: int
    namn: str
    natt: ip.IPv4Network
    isolerad: bool = False


@dataclass
class Svi:
    vlan: Vlan
    gateway: ip.IPv4Interface


@dataclass
class Lank:
    """Punkt-till-punkt /31 mellan core och en distributionsswitch."""
    core_if: str
    dist_if: str
    core_ip: ip.IPv4Interface
    dist_ip: ip.IPv4Interface
    dist: str


@dataclass
class Port:
    nummer: int
    vlan: Vlan | None          # None = parkerad och avstängd


@dataclass
class Enhet:
    namn: str
    roll: str
    plattform: str
    byggnad: str = ""
    upplank: str = ""
    loopback: ip.IPv4Interface | None = None
    hantering: ip.IPv4Interface | None = None
    svi: list[Svi] = field(default_factory=list)
    lankar: list[Lank] = field(default_factory=list)
    trunkar: list[tuple[str, str, list[int]]] = field(default_factory=list)   # (gränssnitt, motpart, vlan)
    portar: list[Port] = field(default_factory=list)
    vlan: list[Vlan] = field(default_factory=list)


@dataclass
class Natverk:
    namn: str
    doman: str
    ntp: list[str]
    syslog: str
    dns: str
    dhcp: str
    vlan: dict[int, Vlan]
    enheter: dict[str, Enhet]
    servrar: ip.IPv4Interface
    internet: ip.IPv4Interface
    brandvagg: ip.IPv4Address
    hantering_natt: dict[str, ip.IPv4Network]


def _intervall(s: str | int) -> list[int]:
    ut: list[int] = []
    for del_ in str(s).split(","):
        m = re.fullmatch(r"\s*(\d+)\s*(?:-\s*(\d+))?\s*", del_)
        if not m:
            raise ModellFel(f"ogiltigt portintervall: {s!r}")
        a, b = int(m[1]), int(m[2] or m[1])
        if a > b:
            raise ModellFel(f"baklänges portintervall: {s!r}")
        ut.extend(range(a, b + 1))
    return ut


def _natt(s: str, vad: str) -> ip.IPv4Network:
    try:
        return ip.IPv4Network(s)
    except ValueError as e:
        raise ModellFel(f"{vad}: {e}") from e


def las(sokvag: Path | str) -> Natverk:
    return bygg_modell(yaml.safe_load(Path(sokvag).read_text(encoding="utf-8")))


def bygg_modell(d: dict) -> Natverk:
    plan = d["adressplan"]
    lb_natt = _natt(plan["loopback"], "loopback")
    lank_natt = _natt(plan["lankar"], "lankar")
    hant_natt = _natt(plan["hantering"], "hantering")
    srv_natt = _natt(plan["servrar"], "servrar")
    inet_natt = _natt(plan["internet"], "internet")

    # VLAN
    vlans: dict[int, Vlan] = {}
    for v in d["vlan"]:
        vid = int(v["id"])
        if not 2 <= vid <= 4094 or vid in RESERVERADE_VLAN:
            raise ModellFel(f"VLAN {vid} är ogiltigt eller reserverat ({sorted(RESERVERADE_VLAN)})")
        if vid in vlans:
            raise ModellFel(f"VLAN {vid} finns två gånger")
        if any(x.namn == v["namn"] for x in vlans.values()):
            raise ModellFel(f"VLAN-namnet {v['namn']} finns två gånger")
        vlans[vid] = Vlan(vid, v["namn"], _natt(v["natt"], f"VLAN {vid}"), bool(v.get("isolerad", False)))
    per_namn = {v.namn: v for v in vlans.values()}

    # Inga överlappande nät någonstans.
    alla = [("loopback", lb_natt), ("lankar", lank_natt), ("hantering", hant_natt),
            ("servrar", srv_natt), ("internet", inet_natt)] + [(f"VLAN {v.id}", v.natt) for v in vlans.values()]
    for i, (na, a) in enumerate(alla):
        for nb, b in alla[i + 1:]:
            if a.overlaps(b):
                raise ModellFel(f"{na} ({a}) överlappar {nb} ({b})")

    # Enheter
    enheter: dict[str, Enhet] = {}
    for e in d["enheter"]:
        if e["namn"] in enheter:
            raise ModellFel(f"enheten {e['namn']} finns två gånger")
        if e["roll"] not in ROLLER:
            raise ModellFel(f"{e['namn']}: okänd roll {e['roll']}")
        if e["plattform"] not in PLATTFORMAR[e["roll"]]:
            raise ModellFel(f"{e['namn']}: plattformen {e['plattform']} stöds inte för rollen {e['roll']}")
        enheter[e["namn"]] = Enhet(e["namn"], e["roll"], e["plattform"], str(e.get("byggnad", "")), e.get("upplank", ""))

    cores = [x for x in enheter.values() if x.roll == "core"]
    if len(cores) != 1:
        raise ModellFel("exakt en core-switch stöds")
    core = cores[0]
    dists = [x for x in enheter.values() if x.roll == "dist"]
    rad = {e["namn"]: e for e in d["enheter"]}

    for x in enheter.values():
        if x.roll == "core":
            continue
        mal = enheter.get(x.upplank)
        if mal is None:
            raise ModellFel(f"{x.namn}: upplänken {x.upplank!r} finns inte")
        krav = "core" if x.roll == "dist" else "dist"
        if mal.roll != krav:
            raise ModellFel(f"{x.namn}: en {x.roll}-switch ska kopplas till {krav}, inte {mal.roll}")

    # Loopbacks i ordning: core först, sedan dist.
    lb_varden = list(lb_natt.hosts())
    for i, x in enumerate([core] + dists):
        x.loopback = ip.IPv4Interface(f"{lb_varden[i]}/32")

    # Länknät /31 och gränssnitt.
    lanknat = list(lank_natt.subnets(new_prefix=31))
    if len(dists) > len(lanknat):
        raise ModellFel("länknätet räcker inte till alla distributionsswitchar")
    hant_byggnad = list(hant_natt.subnets(new_prefix=24))
    hantering_natt: dict[str, ip.IPv4Network] = {}
    for i, dist in enumerate(dists):
        n = lanknat[i]
        lank = Lank(core_if=f"ge-0/0/{i}", dist_if="GigabitEthernet1/1/1",
                    core_ip=ip.IPv4Interface(f"{n.network_address}/31"),
                    dist_ip=ip.IPv4Interface(f"{n.network_address + 1}/31"), dist=dist.namn)
        core.lankar.append(lank)
        dist.lankar.append(lank)

        # VLAN på distributionen och deras gateways: /24 nummer i+1 ur VLAN:ets nät.
        if not dist.byggnad:
            raise ModellFel(f"{dist.namn}: byggnad saknas")
        for vid in rad[dist.namn].get("vlan", []):
            if vid not in vlans:
                raise ModellFel(f"{dist.namn}: VLAN {vid} är inte definierat")
            delnat = list(vlans[vid].natt.subnets(new_prefix=24))
            if i + 1 >= len(delnat):
                raise ModellFel(f"VLAN {vid}: nätet räcker inte till byggnad {dist.byggnad}")
            sub = delnat[i + 1]
            dist.svi.append(Svi(vlans[vid], ip.IPv4Interface(f"{sub.network_address + 1}/{sub.prefixlen}")))
            dist.vlan.append(vlans[vid])
        hn = hant_byggnad[i + 1]
        hantering_natt[dist.namn] = hn
        dist.hantering = ip.IPv4Interface(f"{hn.network_address + 1}/24")

    # Accessswitchar: portar, trunk mot dist, hanterings-IP.
    for dist in dists:
        under = [x for x in enheter.values() if x.roll == "access" and x.upplank == dist.namn]
        for j, acc in enumerate(under):
            hn = hantering_natt[dist.namn]
            acc.hantering = ip.IPv4Interface(f"{hn.network_address + 11 + j}/24")
            anvanda: dict[int, str] = {}
            behov: set[int] = set()
            for vnamn, intervall in (rad[acc.namn].get("portar") or {}).items():
                v = per_namn.get(vnamn)
                if v is None:
                    raise ModellFel(f"{acc.namn}: okänt VLAN-namn {vnamn!r}")
                if v not in dist.vlan:
                    raise ModellFel(f"{acc.namn}: VLAN {vnamn} finns inte på {dist.namn}")
                for p in _intervall(intervall):
                    if not 1 <= p <= ACCESSPORTAR:
                        raise ModellFel(f"{acc.namn}: port {p} finns inte (1–{ACCESSPORTAR})")
                    if p in anvanda:
                        raise ModellFel(f"{acc.namn}: port {p} ligger i både {anvanda[p]} och {vnamn}")
                    anvanda[p] = vnamn
                behov.add(v.id)
            acc.portar = [Port(p, per_namn[anvanda[p]] if p in anvanda else None) for p in range(1, ACCESSPORTAR + 1)]
            acc.vlan = [v for v in dist.vlan if v.id in behov]
            trunk_vlan = sorted(behov | {HANTERING_VLAN})
            acc.trunkar.append(("GigabitEthernet1/1/1", dist.namn, trunk_vlan))
            dist.trunkar.append((f"GigabitEthernet1/0/{j + 1}", acc.namn, trunk_vlan))

    srv = ip.IPv4Interface(f"{srv_natt.network_address + 1}/{srv_natt.prefixlen}")
    inet = ip.IPv4Interface(f"{inet_natt.network_address + 1}/{inet_natt.prefixlen}")
    for namn in ("dns", "dhcp", "syslog"):
        if ip.IPv4Address(d[namn]) not in srv_natt:
            raise ModellFel(f"{namn}-servern {d[namn]} ligger inte i servernätet {srv_natt}")

    return Natverk(
        namn=d["namn"], doman=d["doman"], ntp=[str(x) for x in d.get("ntp", [])], syslog=d["syslog"],
        dns=d["dns"], dhcp=d["dhcp"], vlan=vlans, enheter=enheter, servrar=srv, internet=inet,
        brandvagg=inet_natt.network_address + 2, hantering_natt=hantering_natt,
    )
