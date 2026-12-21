# Adressplan – Campus Exempel

Genererad från natverk.yaml.

## Byggnader och VLAN

| Byggnad | Distribution | VLAN | Namn | Nät | Gateway |
|---|---|---|---|---|---|
| A | dist-a | 10 | personal | 10.10.1.0/24 | 10.10.1.1 |
| A | dist-a | 20 | studenter | 10.20.1.0/24 | 10.20.1.1 |
| A | dist-a | 30 | skrivare | 10.30.1.0/24 | 10.30.1.1 |
| A | dist-a | 40 | gaster (isolerat) | 10.40.1.0/24 | 10.40.1.1 |
| A | dist-a | 99 | hantering | 10.99.1.0/24 | 10.99.1.1 |
| B | dist-b | 10 | personal | 10.10.2.0/24 | 10.10.2.1 |
| B | dist-b | 20 | studenter | 10.20.2.0/24 | 10.20.2.1 |
| B | dist-b | 30 | skrivare | 10.30.2.0/24 | 10.30.2.1 |
| B | dist-b | 99 | hantering | 10.99.2.0/24 | 10.99.2.1 |

## Enheter

| Enhet | Roll | Plattform | Loopback | Hantering |
|---|---|---|---|---|
| core1 | core | junos | 10.255.0.1 | - |
| dist-a | dist | ios | 10.255.0.2 | 10.99.1.1 |
| dist-b | dist | ios | 10.255.0.3 | 10.99.2.1 |
| acc-a1 | access | ios | - | 10.99.1.11 |
| acc-a2 | access | ios | - | 10.99.1.12 |
| acc-b1 | access | ios | - | 10.99.2.11 |

## Länkar

| Core | Gränssnitt | Distribution | Gränssnitt | Nät |
|---|---|---|---|---|
| core1 10.254.0.0 | ge-0/0/0 | dist-a 10.254.0.1 | GigabitEthernet1/1/1 | 10.254.0.0/31 |
| core1 10.254.0.2 | ge-0/0/1 | dist-b 10.254.0.3 | GigabitEthernet1/1/1 | 10.254.0.2/31 |

## Accessportar

| Switch | VLAN | Portar |
|---|---|---|
| acc-a1 | personal | 1–24 |
| acc-a1 | skrivare | 25–26 |
| acc-a1 | gaster | 27–30 |
| acc-a1 | ledig (avstängd) | 31–48 |
| acc-a2 | studenter | 1–40 |
| acc-a2 | skrivare | 41–42 |
| acc-a2 | ledig (avstängd) | 43–48 |
| acc-b1 | personal | 1–16 |
| acc-b1 | studenter | 17–44 |
| acc-b1 | skrivare | 45–46 |
| acc-b1 | ledig (avstängd) | 47–48 |
