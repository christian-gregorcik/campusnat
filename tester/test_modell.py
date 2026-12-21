import copy
from pathlib import Path

import pytest
import yaml

from campusnat.modell import ModellFel, bygg_modell

RAD = yaml.safe_load((Path(__file__).resolve().parent.parent / "natverk.yaml").read_text(encoding="utf-8"))


def modell(andra=None):
    d = copy.deepcopy(RAD)
    if andra:
        andra(d)
    return bygg_modell(d)


def test_adressplanen_raknas_ut():
    n = modell()
    a, b, core = n.enheter["dist-a"], n.enheter["dist-b"], n.enheter["core1"]
    assert str(core.loopback) == "10.255.0.1/32" and str(a.loopback) == "10.255.0.2/32"
    assert [str(s.gateway) for s in a.svi] == ["10.10.1.1/24", "10.20.1.1/24", "10.30.1.1/24", "10.40.1.1/24"]
    assert [str(s.gateway) for s in b.svi] == ["10.10.2.1/24", "10.20.2.1/24", "10.30.2.1/24"]
    assert [(str(lk.core_ip), str(lk.dist_ip)) for lk in core.lankar] == [("10.254.0.0/31", "10.254.0.1/31"),
                                                                       ("10.254.0.2/31", "10.254.0.3/31")]
    assert str(n.enheter["acc-a2"].hantering) == "10.99.1.12/24"


def test_accessportar_och_trunkar():
    n = modell()
    acc = n.enheter["acc-a1"]
    assert [p.vlan.namn for p in acc.portar[:24]] == ["personal"] * 24
    assert all(p.vlan is None for p in acc.portar[30:])
    assert [(t.granssnitt, t.motpart, t.vlan) for t in acc.trunkar] == [("GigabitEthernet1/1/1", "dist-a", [10, 30, 40, 99])]
    assert ("GigabitEthernet1/0/1", "acc-a1", [10, 30, 40, 99]) in [(t.granssnitt, t.motpart, t.vlan) for t in n.enheter["dist-a"].trunkar]


def _vlan(d, i, **k):
    d["vlan"][i].update(k)


def _enhet(namn):
    def hitta(d):
        return next(e for e in d["enheter"] if e["namn"] == namn)
    return hitta


@pytest.mark.parametrize("andra, text", [
    (lambda d: _vlan(d, 1, id=10), "två gånger"),
    (lambda d: _vlan(d, 0, id=99), "reserverat"),
    (lambda d: _vlan(d, 0, id=5000), "reserverat"),
    (lambda d: _vlan(d, 1, natt="10.10.128.0/17"), "överlappar"),
    (lambda d: d["adressplan"].update(servrar="10.10.5.0/24"), "överlappar"),
    (lambda d: _enhet("acc-b1")(d)["portar"].update(gaster="47-48"), "finns inte på dist-b"),
    (lambda d: _enhet("acc-a1")(d)["portar"].update(skrivare="24-26"), "både"),
    (lambda d: _enhet("acc-a1")(d)["portar"].update(skrivare="47-49"), "finns inte"),
    (lambda d: _enhet("acc-a1")(d)["portar"].update(skrivare="26-25"), "baklänges"),
    (lambda d: _enhet("acc-a1")(d).update(upplank="core1"), "ska kopplas till dist"),
    (lambda d: _enhet("acc-a1")(d).update(upplank="dist-x"), "finns inte"),
    (lambda d: _enhet("dist-a")(d).update(plattform="eos"), "stöds inte"),
    (lambda d: _enhet("dist-a")(d)["vlan"].append(77), "inte definierat"),
    (lambda d: d.update(dns="8.8.8.8"), "servernätet"),
    (lambda d: d["enheter"].append({"namn": "core2", "roll": "core", "plattform": "junos"}), "exakt en core"),
])
def test_fel_i_modellen_stoppas(andra, text):
    with pytest.raises(ModellFel, match=text):
        modell(andra)


def test_ny_byggnad_far_nasta_lediga_nat():
    def ny(d):
        d["enheter"].append({"namn": "dist-c", "roll": "dist", "plattform": "ios", "byggnad": "C", "upplank": "core1", "vlan": [10]})
    n = modell(ny)
    c = n.enheter["dist-c"]
    assert str(c.svi[0].gateway) == "10.10.3.1/24"
    assert str(c.lankar[0].dist_ip) == "10.254.0.5/31" and c.lankar[0].core_if == "ge-0/0/2"
