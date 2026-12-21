"""Kör konfigurationen genom Batfish, som bygger en modell av hela nätet.

Kräver en Batfish-server (docker run -p 9996:9996 batfish/allinone) och
miljövariabeln BATFISH_HOST. Utan den hoppas testerna över lokalt; i CI
körs de alltid.
"""
import os
from pathlib import Path

import pytest

pytest.importorskip("pybatfish")
if not os.environ.get("BATFISH_HOST"):
    pytest.skip("BATFISH_HOST saknas", allow_module_level=True)

from pybatfish.client.session import Session  # noqa: E402
from pybatfish.datamodel import HeaderConstraints  # noqa: E402

KONFIG = Path(__file__).resolve().parent.parent / "konfig"


@pytest.fixture(scope="module")
def bf():
    s = Session(host=os.environ["BATFISH_HOST"])
    s.set_network("campusnat")
    s.init_snapshot(str(KONFIG), name="aktuell", overwrite=True)
    return s


def test_alla_filer_tolkas_helt(bf):
    df = bf.q.fileParseStatus().answer().frame()
    assert len(df) == 6
    assert set(df["Status"]) == {"PASSED"}, df.to_string()


def test_inga_varningar_vid_tolkning(bf):
    df = bf.q.parseWarning().answer().frame()
    assert df.empty, df.to_string()


def test_inga_odefinierade_referenser(bf):
    df = bf.q.undefinedReferences().answer().frame()
    assert df.empty, df.to_string()


def test_inga_dubbla_ip_adresser(bf):
    df = bf.q.ipOwners(duplicatesOnly=True).answer().frame()
    assert df.empty, df.to_string()


def test_alla_ospf_grannskap_kommer_upp(bf):
    df = bf.q.ospfSessionCompatibility().answer().frame()
    assert len(df) == 4, df.to_string()           # två länkar, sedda från båda hållen
    assert set(df["Session_Status"]) == {"ESTABLISHED"}, df.to_string()


@pytest.mark.parametrize("dist", ["dist-a", "dist-b"])
def test_standardvag_fran_core_via_ospf(bf, dist):
    df = bf.q.routes(nodes=dist, network="0.0.0.0/0").answer().frame()
    assert list(df["Protocol"]) == ["ospfE2"], df.to_string()


@pytest.mark.parametrize("dist", ["dist-a", "dist-b"])
def test_servernatet_nas(bf, dist):
    df = bf.q.routes(nodes=dist, network="10.100.0.0/24").answer().frame()
    assert list(df["Protocol"]) == ["ospf"], df.to_string()


def test_accessswitcharna_kan_hanteras_fran_servernatet(bf):
    for acc, adress in (("acc-a1", "10.99.1.11"), ("acc-b1", "10.99.2.11")):
        assert _spar(bf, "core1[ge-0/0/10]", srcIps="10.100.0.30", dstIps=adress, ipProtocols=["tcp"], dstPorts="22") == {"ACCEPTED"}, acc


def _spar(bf, start, **h):
    df = bf.q.traceroute(startLocation=f"@enter({start})", headers=HeaderConstraints(**h)).answer().frame()
    return {t.disposition for t in df.iloc[0]["Traces"]}


def test_personal_nar_servrarna(bf):
    assert _spar(bf, "dist-a[Vlan10]", srcIps="10.10.1.50", dstIps="10.100.0.1", ipProtocols=["icmp"]) == {"ACCEPTED"}


def test_personal_i_a_nar_skrivare_i_b(bf):
    assert _spar(bf, "dist-a[Vlan10]", srcIps="10.10.1.50", dstIps="10.30.2.20", ipProtocols=["tcp"], dstPorts="9100") \
        == {"DELIVERED_TO_SUBNET"}


def test_gaster_stoppas_mot_interna_nat(bf):
    assert _spar(bf, "dist-a[Vlan40]", srcIps="10.40.1.50", dstIps="10.100.0.1", ipProtocols=["tcp"], dstPorts="22") == {"DENIED_IN"}
    assert _spar(bf, "dist-a[Vlan40]", srcIps="10.40.1.50", dstIps="10.10.2.20", ipProtocols=["tcp"], dstPorts="445") == {"DENIED_IN"}


def test_gaster_far_dns_och_internet(bf):
    f = bf.q.testFilters(headers=HeaderConstraints(srcIps="10.40.1.50", dstIps="10.100.0.53", ipProtocols=["udp"], dstPorts="53"),
                         nodes="dist-a", filters="GAST-IN").answer().frame()
    assert list(f["Action"]) == ["PERMIT"]
    ut = _spar(bf, "dist-a[Vlan40]", srcIps="10.40.1.50", dstIps="8.8.8.8", ipProtocols=["tcp"], dstPorts="443")
    assert ut <= {"EXITS_NETWORK", "DELIVERED_TO_SUBNET", "NEIGHBOR_UNREACHABLE", "INSUFFICIENT_INFO"} and "DENIED_IN" not in ut
