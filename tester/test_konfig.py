"""Kontroller av de genererade filerna, utan att någon switch behövs."""
import ipaddress as ip
import re
from pathlib import Path

from campusnat.generera import adressplan, konfigurationer
from campusnat.modell import las

ROT = Path(__file__).resolve().parent.parent
N = las(ROT / "natverk.yaml")
K = konfigurationer(N)


def test_incheckade_filer_matchar_modellen():
    """CI fallerar om någon ändrat i konfig/ för hand eller glömt köra bygg."""
    for namn, text in K.items():
        assert (ROT / "konfig" / "configs" / namn).read_text(encoding="utf-8") == text, namn
    assert (ROT / "konfig" / "ADRESSPLAN.md").read_text(encoding="utf-8") == adressplan(N)


def test_inga_tomma_varden():
    for namn, text in K.items():
        assert "None" not in text and "{{" not in text, namn


def _ip_adresser(text):
    ut = [ip.IPv4Interface(f"{a}/{m}") for a, m in re.findall(r"^ ip address (\S+) (\S+)$", text, re.M)]
    ut += [ip.IPv4Interface(a) for a in re.findall(r"family inet address (\S+)$", text, re.M)]
    return ut


def test_ingen_ip_adress_anvands_tva_ganger():
    sedda = {}
    for namn, text in K.items():
        for a in _ip_adresser(text):
            assert a.ip not in sedda, f"{a.ip} på både {sedda.get(a.ip)} och {namn}"
            sedda[a.ip] = namn


def test_trunkar_tillater_samma_vlan_i_bada_andar():
    tillat = {}
    for namn, text in K.items():
        for desc, vl in re.findall(r"description (?:Trunk|Upplank) till (\S+)\n(?: .*\n)*? switchport trunk allowed vlan (\S+)", text):
            tillat[(namn.removesuffix(".cfg"), desc)] = vl
    assert tillat, "inga trunkar hittades"
    for (a, b), vl in tillat.items():
        assert tillat[(b, a)] == vl, f"{a}<->{b}"


def test_ospf_lankar_ligger_i_samma_31():
    core = K["core1.cfg"]
    for dist in ("dist-a", "dist-b"):
        d = ip.IPv4Interface("/".join(re.search(r"interface GigabitEthernet1/1/1\n(?: .*\n)*? ip address (\S+) (\S+)", K[f"{dist}.cfg"]).groups()))
        c = ip.IPv4Interface(re.search(rf'description "Till {dist} .*"\nset interfaces \S+ unit 0 family inet address (\S+)', core)[1])
        assert c.network == d.network and c.network.prefixlen == 31


def test_gastnatet_ar_isolerat_bara_dar_det_finns():
    assert "ip access-group GAST-IN in" in K["dist-a.cfg"]
    assert "GAST-IN" not in K["dist-b.cfg"]


def test_lediga_portar_ar_avstangda_och_parkerade():
    text = K["acc-a1.cfg"]
    for nr in (31, 48):
        block = re.search(rf"interface GigabitEthernet1/0/{nr}\n((?: .*\n)+)", text)[1]
        assert "switchport access vlan 999" in block and " shutdown" in block


def test_grundskydd_finns_pa_alla_ios():
    for namn, text in K.items():
        if namn.startswith(("dist", "acc")):
            for rad in ("no ip http server", "ip ssh version 2", "transport input ssh", "switchport trunk native vlan 999"):
                assert rad in text, f"{namn}: {rad}"
