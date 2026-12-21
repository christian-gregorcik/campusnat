"""Läser natverk.yaml, kontrollerar den och räknar fram adressplanen.

Allt som går att räkna ut räknas ut här: länknät, gateway-adresser,
loopbacks, hanterings-IP och vilka portar som hamnar i vilket VLAN.
Mallarna får färdiga värden och innehåller ingen logik om adresser.

Modellen byggs i fem steg, ett per funktion, i den ordning de beror
på varandra:

    1. _las_vlan             VLAN-id, namn och nät
    2. _kontrollera_overlapp inga nät i planen får överlappa
    3. _las_enheter          roller, plattformar och upplänkar
    4. _bygg_distribution    loopbacks, /31-länkar och gateways per byggnad
    5. _bygg_access          portar, trunkar och hanterings-IP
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
PARKERING_VLAN = 999            # lediga portar hamnar här, avstängda
RESERVERADE_VLAN = {1, HANTERING_VLAN, PARKERING_VLAN}
ACCESSPORTAR = 48
FORSTA_ACCESS_IP = 11           # .1 är distributionens gateway, .11 och uppåt är accessswitchar

CORE_UPPLANK = "ge-0/0/{}"
DIST_UPPLANK = "GigabitEthernet1/1/1"
DIST_NEDLANK = "GigabitEthernet1/0/{}"
ACCESS_UPPLANK = "GigabitEthernet1/1/1"


class ModellFel(ValueError):
    """Natverk.yaml går inte att bygga ett nät av. Meddelandet säger vad och var."""


# ---------------------------------------------------------------- modellen

@dataclass
class Vlan:
    id: int
    namn: str
    natt: ip.IPv4Network
    isolerad: bool = False


@dataclass
class Svi:
    """Ett VLAN-gränssnitt på distributionen, gateway för byggnadens klienter."""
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
class Trunk:
    granssnitt: str
    motpart: str
    vlan: list[int]


@dataclass
class Port:
    nummer: int
    vlan: Vlan | None           # None betyder ledig: parkerad och avstängd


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
    trunkar: list[Trunk] = field(default_factory=list)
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

    @property
    def core(self) -> Enhet:
        return next(e for e in self.enheter.values() if e.roll == "core")

    def med_roll(self, roll: str) -> list[Enhet]:
        return [e for e in self.enheter.values() if e.roll == roll]


# ---------------------------------------------------------------- inläsning

def las(sokvag: Path | str) -> Natverk:
    return bygg_modell(yaml.safe_load(Path(sokvag).read_text(encoding="utf-8")))


def bygg_modell(d: dict) -> Natverk:
    plan = {namn: _natt(d["adressplan"][namn], namn) for namn in ("loopback", "lankar", "hantering", "servrar", "internet")}
    vlans = _las_vlan(d["vlan"])
    _kontrollera_overlapp(plan, vlans)
    enheter = _las_enheter(d["enheter"])
    rader = {e["namn"]: e for e in d["enheter"]}
    hantering_natt = _bygg_distribution(enheter, rader, vlans, plan)
    _bygg_access(enheter, rader, vlans, hantering_natt)

    for tjanst in ("dns", "dhcp", "syslog"):
        if ip.IPv4Address(d[tjanst]) not in plan["servrar"]:
            raise ModellFel(f"{tjanst}-servern {d[tjanst]} ligger inte i servernätet {plan['servrar']}")

    return Natverk(
        namn=d["namn"],
        doman=d["doman"],
        ntp=[str(x) for x in d.get("ntp", [])],
        syslog=d["syslog"],
        dns=d["dns"],
        dhcp=d["dhcp"],
        vlan=vlans,
        enheter=enheter,
        servrar=_forsta_adress(plan["servrar"]),
        internet=_forsta_adress(plan["internet"]),
        brandvagg=plan["internet"].network_address + 2,
        hantering_natt=hantering_natt,
    )


def _las_vlan(rader: list[dict]) -> dict[int, Vlan]:
    vlans: dict[int, Vlan] = {}
    for v in rader:
        vid = int(v["id"])
        if not 2 <= vid <= 4094 or vid in RESERVERADE_VLAN:
            raise ModellFel(f"VLAN {vid} är ogiltigt eller reserverat ({sorted(RESERVERADE_VLAN)})")
        if vid in vlans:
            raise ModellFel(f"VLAN {vid} finns två gånger")
        if any(x.namn == v["namn"] for x in vlans.values()):
            raise ModellFel(f"VLAN-namnet {v['namn']} finns två gånger")
        vlans[vid] = Vlan(vid, v["namn"], _natt(v["natt"], f"VLAN {vid}"), bool(v.get("isolerad", False)))
    return vlans


def _kontrollera_overlapp(plan: dict[str, ip.IPv4Network], vlans: dict[int, Vlan]) -> None:
    alla = list(plan.items()) + [(f"VLAN {v.id}", v.natt) for v in vlans.values()]
    for i, (namn_a, a) in enumerate(alla):
        for namn_b, b in alla[i + 1:]:
            if a.overlaps(b):
                raise ModellFel(f"{namn_a} ({a}) överlappar {namn_b} ({b})")


def _las_enheter(rader: list[dict]) -> dict[str, Enhet]:
    enheter: dict[str, Enhet] = {}
    for e in rader:
        namn = e["namn"]
        if namn in enheter:
            raise ModellFel(f"enheten {namn} finns två gånger")
        if e["roll"] not in ROLLER:
            raise ModellFel(f"{namn}: okänd roll {e['roll']}")
        if e["plattform"] not in PLATTFORMAR[e["roll"]]:
            raise ModellFel(f"{namn}: plattformen {e['plattform']} stöds inte för rollen {e['roll']}")
        enheter[namn] = Enhet(namn, e["roll"], e["plattform"], str(e.get("byggnad", "")), e.get("upplank", ""))

    if sum(e.roll == "core" for e in enheter.values()) != 1:
        raise ModellFel("exakt en core-switch stöds")

    krav = {"dist": "core", "access": "dist"}
    for e in enheter.values():
        if e.roll == "core":
            continue
        mal = enheter.get(e.upplank)
        if mal is None:
            raise ModellFel(f"{e.namn}: upplänken {e.upplank!r} finns inte")
        if mal.roll != krav[e.roll]:
            raise ModellFel(f"{e.namn}: en {e.roll}-switch ska kopplas till {krav[e.roll]}, inte {mal.roll}")
    return enheter


def _bygg_distribution(enheter: dict[str, Enhet], rader: dict[str, dict], vlans: dict[int, Vlan],
                       plan: dict[str, ip.IPv4Network]) -> dict[str, ip.IPv4Network]:
    """Byggnad nummer n (räknat från 1) får /24 nummer n ur varje VLAN-nät och ur hanteringsnätet."""
    core = next(e for e in enheter.values() if e.roll == "core")
    dists = [e for e in enheter.values() if e.roll == "dist"]

    loopbacks = plan["loopback"].hosts()
    for e in [core, *dists]:
        e.loopback = ip.IPv4Interface(f"{next(loopbacks)}/32")

    lanknat = list(plan["lankar"].subnets(new_prefix=31))
    hantering_per_byggnad = list(plan["hantering"].subnets(new_prefix=24))
    if len(dists) >= min(len(lanknat), len(hantering_per_byggnad)):
        raise ModellFel("länknätet eller hanteringsnätet räcker inte till alla distributionsswitchar")

    hantering_natt: dict[str, ip.IPv4Network] = {}
    for i, dist in enumerate(dists):
        nummer = i + 1
        if not dist.byggnad:
            raise ModellFel(f"{dist.namn}: byggnad saknas")

        lank = Lank(core_if=CORE_UPPLANK.format(i), dist_if=DIST_UPPLANK,
                    core_ip=ip.IPv4Interface(f"{lanknat[i].network_address}/31"),
                    dist_ip=ip.IPv4Interface(f"{lanknat[i].network_address + 1}/31"), dist=dist.namn)
        core.lankar.append(lank)
        dist.lankar.append(lank)

        for vid in rader[dist.namn].get("vlan", []):
            if vid not in vlans:
                raise ModellFel(f"{dist.namn}: VLAN {vid} är inte definierat")
            delnat = list(vlans[vid].natt.subnets(new_prefix=24))
            if nummer >= len(delnat):
                raise ModellFel(f"VLAN {vid}: nätet räcker inte till byggnad {dist.byggnad}")
            dist.svi.append(Svi(vlans[vid], _forsta_adress(delnat[nummer])))
            dist.vlan.append(vlans[vid])

        hantering_natt[dist.namn] = hantering_per_byggnad[nummer]
        dist.hantering = _forsta_adress(hantering_per_byggnad[nummer])
    return hantering_natt


def _bygg_access(enheter: dict[str, Enhet], rader: dict[str, dict], vlans: dict[int, Vlan],
                 hantering_natt: dict[str, ip.IPv4Network]) -> None:
    """Portar per VLAN, trunk mot distributionen och hanterings-IP i byggnadens nät."""
    per_namn = {v.namn: v for v in vlans.values()}
    for dist in (e for e in enheter.values() if e.roll == "dist"):
        under = [e for e in enheter.values() if e.roll == "access" and e.upplank == dist.namn]
        for j, acc in enumerate(under):
            natt = hantering_natt[dist.namn]
            acc.hantering = ip.IPv4Interface(f"{natt.network_address + FORSTA_ACCESS_IP + j}/{natt.prefixlen}")

            port_till_vlan = _fordela_portar(acc.namn, rader[acc.namn].get("portar") or {}, per_namn, dist)
            acc.portar = [Port(p, port_till_vlan.get(p)) for p in range(1, ACCESSPORTAR + 1)]
            anvanda = {v.id for v in port_till_vlan.values()}
            acc.vlan = [v for v in dist.vlan if v.id in anvanda]

            # Trunken bär bara de VLAN som switchen har portar i, plus hantering.
            pa_trunken = sorted(anvanda | {HANTERING_VLAN})
            acc.trunkar.append(Trunk(ACCESS_UPPLANK, dist.namn, pa_trunken))
            dist.trunkar.append(Trunk(DIST_NEDLANK.format(j + 1), acc.namn, pa_trunken))


def _fordela_portar(switch: str, portar: dict[str, str], per_namn: dict[str, Vlan], dist: Enhet) -> dict[int, Vlan]:
    resultat: dict[int, Vlan] = {}
    for vlan_namn, intervall in portar.items():
        vlan = per_namn.get(vlan_namn)
        if vlan is None:
            raise ModellFel(f"{switch}: okänt VLAN-namn {vlan_namn!r}")
        if vlan not in dist.vlan:
            raise ModellFel(f"{switch}: VLAN {vlan_namn} finns inte på {dist.namn}")
        for p in _intervall(intervall):
            if not 1 <= p <= ACCESSPORTAR:
                raise ModellFel(f"{switch}: port {p} finns inte (1–{ACCESSPORTAR})")
            if p in resultat:
                raise ModellFel(f"{switch}: port {p} ligger i både {resultat[p].namn} och {vlan_namn}")
            resultat[p] = vlan
    return resultat


# ---------------------------------------------------------------- hjälpfunktioner

def _intervall(text: str | int) -> list[int]:
    """'1-24' eller '1-4,9,12-13' till en lista med portnummer."""
    portar: list[int] = []
    for bit in str(text).split(","):
        m = re.fullmatch(r"\s*(\d+)\s*(?:-\s*(\d+))?\s*", bit)
        if not m:
            raise ModellFel(f"ogiltigt portintervall: {text!r}")
        forsta, sista = int(m[1]), int(m[2] or m[1])
        if forsta > sista:
            raise ModellFel(f"baklänges portintervall: {text!r}")
        portar.extend(range(forsta, sista + 1))
    return portar


def _natt(text: str, vad: str) -> ip.IPv4Network:
    try:
        return ip.IPv4Network(text)
    except ValueError as e:
        raise ModellFel(f"{vad}: {e}") from e


def _forsta_adress(natt: ip.IPv4Network) -> ip.IPv4Interface:
    """Gatewayen ligger alltid på nätets första adress, .1."""
    return ip.IPv4Interface(f"{natt.network_address + 1}/{natt.prefixlen}")
