# campusnat

[![CI](https://github.com/christian-gregorcik/campusnat/actions/workflows/ci.yml/badge.svg)](https://github.com/christian-gregorcik/campusnat/actions/workflows/ci.yml)

Ett campusnät beskrivet i en YAML-fil. Ur den genereras konfigurationen
för varje switch, Junos för core och Cisco IOS för distribution och
access, plus en adressplan. Varje ändring kontrolleras två gånger innan
den når en switch: först av modellen själv, sedan av
[Batfish](https://github.com/batfish/batfish), som läser alla
konfigurationer och räknar ut hur nätet faktiskt kommer att bete sig.

```
python -m campusnat kontrollera     # validera natverk.yaml
python -m campusnat diff            # vad skulle ändras i konfig/?
python -m campusnat bygg            # skriv konfig/configs/*.cfg och ADRESSPLAN.md
```

## Nätet i exemplet

```
                  brandvägg
                      |
     serverhall --- core1 (Junos) ---- OSPF area 0, /31-länkar
                    /        \
          dist-a (IOS)      dist-b (IOS)      SVI per VLAN, DHCP-relay
           /      \              |
       acc-a1   acc-a2        acc-b1          trunkar, accessportar
```

Fyra VLAN (personal, studenter, skrivare, gäster), ett hanterings-VLAN
och ett parkerings-VLAN för lediga portar. Se
[konfig/ADRESSPLAN.md](konfig/ADRESSPLAN.md) och
[konfig/configs/](konfig/configs/).

## Vad som räknas ut

Den som lägger till en byggnad skriver en rad i `natverk.yaml`. Resten
räknas fram:

- **Adresser**: varje VLAN har ett /16, och byggnad nummer *n* får
  /24 nummer *n* ur det. Gateway är alltid `.1`.
- **Länkar**: ett /31 per distributionsswitch ur länknätet, med
  gränssnitt på båda sidor.
- **Loopbacks och router-id** i ordning.
- **Trunkar**: bara de VLAN som accessswitchen faktiskt har portar i,
  plus hantering. Samma lista i båda ändar.
- **Accessportar**: intervall per VLAN. Portar som inte nämns stängs av
  och läggs i parkerings-VLAN 999.

Gäst-VLAN märkt `isolerad: true` får en ACL som släpper igenom DHCP och
DNS men stoppar allt mot interna nät.

Grundskydd på alla switchar: bara SSH v2, ingen webbserver, BPDU guard
och portfast på accessportar, DHCP snooping med betrodd upplänk, native
VLAN 999 på trunkar, ett filter som skyddar Junos-routerns
kontrollplan.

## Kontroll 1: modellen

Fel stoppas innan något genereras, med ett meddelande som säger vad som
är fel och var:

- överlappande nät, var de än finns i planen
- dubbla eller reserverade VLAN-id (1, 99, 999)
- en port som ligger i två VLAN, eller som inte finns
- ett VLAN på en accessport som inte finns på distributionsswitchen
- en upplänk till fel sorts switch, eller till en som inte finns
- DNS, DHCP eller syslog utanför servernätet

## Kontroll 2: Batfish

Batfish tolkar de genererade filerna som en riktig switch skulle och
bygger en modell av hela nätet. Testerna i `tester/test_batfish.py`
kräver att:

- alla sex filer tolkas helt, utan en enda varning
- inga odefinierade referenser finns (en ACL eller prefixlista som
  används men inte finns)
- ingen IP-adress finns på två ställen
- alla fyra OSPF-grannskap kommer upp, Junos mot IOS
- båda distributionsswitcharna lär sig standardvägen från core via OSPF
  och når servernätet
- personal når servrarna och skrivare i en annan byggnad
- gäster stoppas mot servrar och andra byggnader men får DNS och internet

GitHub Actions kör båda kontrollerna vid varje push, med Batfish som
tjänst i en container. Dessutom fallerar CI om filerna i `konfig/` inte
stämmer med modellen, så ingen kan ändra en switch för hand utan att
det syns.

## Så är koden uppbyggd

```
natverk.yaml ──► modell.py ──► Natverk ──► generera.py + mallar/*.j2 ──► konfig/
                (kontroll 1)                                               │
                                                        Batfish (kontroll 2) ◄┘
```

| Fil | Ansvar |
|---|---|
| `natverk.yaml` | Den enda källan. Byggnader, VLAN, switchar och portar. |
| `campusnat/modell.py` | Läser YAML, stoppar fel och räknar ut alla adresser, i fem namngivna steg. |
| `campusnat/mallar/` | En Jinja2-mall per roll och plattform. Bara utskrift, ingen adresslogik. |
| `campusnat/generera.py` | Fyller mallarna och skriver adressplanen. |
| `campusnat/cli.py` | `bygg`, `kontrollera` och `diff`. |
| `tester/` | Modellens felkontroller, de genererade filerna och Batfish. |

Mallarna körs med `StrictUndefined`, så ett stavfel i en mall stoppar
bygget i stället för att ge en tom rad i en switchkonfiguration.

## Köra Batfish lokalt

```
docker run -d -p 9996:9996 -p 9997:9997 batfish/allinone
pip install -e ".[dev,batfish]"
BATFISH_HOST=localhost pytest
```

## Begränsningar

- En core-switch. Två core med VRRP och ECMP är nästa steg.
- Konfigurationen är kontrollerad i Batfish, inte provladdad på riktig
  hårdvara. Modellnamn och portnumrering (Gi1/0/x, Gi1/1/1, ge-0/0/x)
  behöver anpassas till de switchar som finns på plats.
- Lösenord, SNMP och AAA ingår inte. De ska komma från ett valv, inte
  ligga i git.
