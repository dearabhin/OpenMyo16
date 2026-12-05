#!/usr/bin/env python3
"""Capsule board netlist as code. Writes out/netlist.csv, out/bom.csv, out/netlist.txt
and checks the result (every ADS1299 pin accounted for, no dangling nets).

Pins are given by NAME for every part except the ADS1299, whose TQFP-64 pin numbers
are taken from the TI datasheet (SBAS499). Draw the schematic in your EDA tool with
library symbols and connect by name; the symbol supplies the pad numbers.
"""
import collections, csv, os
import pinmap

nets = collections.defaultdict(list)
parts = {}          # ref -> (value, package, mpn, note)
NC = set()


def part(ref, value, package, mpn="", note=""):
    parts[ref] = (value, package, mpn, note)


def c(ref, pin, net):
    nets[net].append((ref, str(pin)))


def two(ref, value, package, a, b, mpn="", note=""):
    part(ref, value, package, mpn, note)
    c(ref, 1, a); c(ref, 2, b)


ADS_PINS = {1: "IN8N", 2: "IN8P", 3: "IN7N", 4: "IN7P", 5: "IN6N", 6: "IN6P", 7: "IN5N", 8: "IN5P",
            9: "IN4N", 10: "IN4P", 11: "IN3N", 12: "IN3P", 13: "IN2N", 14: "IN2P", 15: "IN1N", 16: "IN1P",
            17: "SRB1", 18: "SRB2", 19: "AVDD", 20: "AVSS", 21: "AVDD", 22: "AVDD", 23: "AVSS",
            24: "VREFP", 25: "VREFN", 26: "VCAP4", 27: "NC", 28: "VCAP1", 29: "NC", 30: "VCAP2",
            31: "RESV1", 32: "AVSS", 33: "DGND", 34: "DIN", 35: "PWDN", 36: "RESET", 37: "CLK",
            38: "START", 39: "CS", 40: "SCLK", 41: "DAISY_IN", 42: "GPIO1", 43: "DOUT", 44: "GPIO2",
            45: "GPIO3", 46: "GPIO4", 47: "DRDY", 48: "DVDD", 49: "DGND", 50: "DVDD", 51: "DGND",
            52: "CLKSEL", 53: "AVSS1", 54: "AVDD1", 55: "VCAP3", 56: "AVDD", 57: "AVSS", 58: "AVSS",
            59: "AVDD", 60: "BIASREF", 61: "BIASINV", 62: "BIASIN", 63: "BIASOUT", 64: "RESERVED"}
ADS_NUM = {}
for num, name in ADS_PINS.items():
    ADS_NUM.setdefault(name, []).append(num)

cap_n = [0]
def cap(value, a, b="GND", package="0402", note=""):
    cap_n[0] += 1
    two(f"C{cap_n[0]}", value, package, a, b, note=note)

res_n = [0]
def res(value, a, b, package="0402", note=""):
    res_n[0] += 1
    two(f"R{res_n[0]}", value, package, a, b, note=note)


def ads(ref, first):
    part(ref, "ADS1299IPAG", "TQFP-64 10x10 mm, 0.5 mm pitch", "ADS1299IPAGR")
    av = f"AVDD_{ref}"
    def p(name, net):
        for n in ADS_NUM[name]:
            c(ref, n, net)
    p("AVDD", av); p("AVDD1", av); p("AVSS", "GND"); p("AVSS1", "GND")
    p("DVDD", "DVDD"); p("DGND", "GND"); p("VREFN", "GND"); p("RESV1", "GND")
    p("VREFP", f"VREFP_{ref}"); cap("10uF X5R 10V", f"VREFP_{ref}", package="0603"); cap("100nF", f"VREFP_{ref}")
    p("VCAP1", f"VCAP1_{ref}"); cap("100uF X5R 6.3V", f"VCAP1_{ref}", package="1206", note="datasheet value; 22-47 uF also used in practice")
    for k in (2, 4):
        p(f"VCAP{k}", f"VCAP{k}_{ref}"); cap("1uF", f"VCAP{k}_{ref}")
    p("VCAP3", f"VCAP3_{ref}"); cap("1uF", f"VCAP3_{ref}"); cap("100nF", f"VCAP3_{ref}")
    for _ in range(3):
        cap("1uF", av); cap("100nF", av)
    cap("1uF", "DVDD"); cap("100nF", "DVDD")
    p("DIN", "ADS_MOSI"); p("SCLK", "ADS_SCLK"); p("CS", "ADS_CS")
    p("PWDN", "ADS_NRST"); p("RESET", "ADS_NRST"); p("CLK", "CLK_2M048")
    p("START", "GND"); p("CLKSEL", "GND")
    for g in ("GPIO1", "GPIO2", "GPIO3", "GPIO4"):
        p(g, f"GPIO_{ref}")
    res("10k", f"GPIO_{ref}", "GND", note="unused ADS GPIOs")
    p("BIASINV", f"BIASINV_{ref}"); p("BIASOUT", f"BIASOUT_{ref}")
    res("1M", f"BIASOUT_{ref}", f"BIASINV_{ref}", note="bias amp feedback")
    cap("1.5nF C0G", f"BIASOUT_{ref}", f"BIASINV_{ref}", note="bias amp feedback")
    for name in ("SRB1", "SRB2", "NC", "RESERVED", "BIASIN", "BIASREF"):
        for n in ADS_NUM[name]:
            NC.add((ref, str(n)))
    if first:
        p("DOUT", "ADS_MISO"); p("DAISY_IN", "DAISY"); p("DRDY", "ADS_DRDY")
    else:
        p("DOUT", "DAISY"); p("DAISY_IN", "GND"); p("DRDY", "TP_DRDY2")
        part("TP1", "test point", "1 mm pad", note="U2 DRDY, scope only"); c("TP1", 1, "TP_DRDY2")


ads("U1", True)
ads("U2", False)

# electrode inputs: FPC -> 2.2k series -> ADS input, 1 nF C0G to ground at the ADS side
part("J1", "FPC 40p 0.5 mm ZIF, TOP contact (contacts face away from the PCB)", "Hirose FH12A-40S-0.5SH(55)", "FH12A-40S-0.5SH(55)")
for pin, net in pinmap.fpc_map().items():
    c("J1", pin, {"SHLD": "GND"}.get(net, net))
for pod in range(pinmap.NPODS):
    dev, ch = pinmap.adc_of_pod(pod)
    for pol in "PN":
        e, a = f"E{pod}_{pol}", f"IN_{dev}_{ch}{pol}"
        res("2.2k 1%", e, a, note="input protection / RFI")
        cap("1nF C0G 5%", a, note="RFI filter, keep P and N matched")
        c(dev, ADS_NUM[f"IN{ch}{pol}"][0], a)
res("1k", "BIASOUT_U1", "BIAS_ELEC", note="bias (driven right leg) to the 16 centre electrodes")

# clock: one 2.048 MHz oscillator feeds both converters so they sample and reset together
part("Y1", "2.048 MHz MEMS oscillator, 3.3 V", "2.5x2.0 mm", "DSC1001CI2-002.0480T")
c("Y1", "VDD", "DVDD"); c("Y1", "GND", "GND"); c("Y1", "STDBY", "DVDD"); c("Y1", "OUT", "CLK_OSC")
res("33R", "CLK_OSC", "CLK_2M048", note="series damping")
cap("100nF", "DVDD", note="Y1")

# power: LiPo -> 5.4 V boost -> ferrite -> low-noise LDOs
part("J2", "JST-SH 2p (battery)", "SM02B-SRSS-TB", "SM02B-SRSS-TB")
c("J2", 1, "BAT_RAW"); c("J2", 2, "GND")
part("SW1", "slide switch SPDT", "JS102011SAQN", "JS102011SAQN"); c("SW1", "COM", "BAT_RAW"); c("SW1", "A", "VBAT"); NC.add(("SW1", "B"))
part("U4", "TPS61023 boost, set to 5.4 V", "SOT-563", "TPS61023DRLR")
c("U4", "VIN", "VBAT"); c("U4", "EN", "VBAT"); c("U4", "GND", "GND"); c("U4", "SW", "BOOST_SW"); c("U4", "VOUT", "V5P4"); c("U4", "FB", "BOOST_FB")
two("L1", "1uH, >= 2 A, shielded", "2520", "VBAT", "BOOST_SW", note="shielded part; keep away from the analog inputs")
res("806k 1%", "V5P4", "BOOST_FB"); res("100k 1%", "BOOST_FB", "GND")
cap("10uF X5R 10V", "VBAT", package="0603"); cap("22uF X5R 10V", "V5P4", package="0805"); cap("22uF X5R 10V", "V5P4", package="0805")
two("FB1", "ferrite 600R@100MHz", "0603", "V5P4", "V5P4_F", "BLM18PG601SN1D")
cap("10uF X5R 10V", "V5P4_F", package="0603")
for ref, mpn, out in (("U5", "TPS7A2050PDBVR", "AVDD"), ("U6", "TPS7A2033PDBVR", "DVDD")):
    part(ref, mpn[:9] + " LDO", "SOT-23-5", mpn)
    c(ref, "IN", "V5P4_F"); c(ref, "EN", "V5P4_F"); c(ref, "GND", "GND"); c(ref, "OUT", out); NC.add((ref, "NC"))
    cap("2.2uF", "V5P4_F"); cap("2.2uF", out)
two("FB2", "ferrite 600R@100MHz", "0603", "AVDD", "AVDD_U1", "BLM18PG601SN1D")
two("FB3", "ferrite 600R@100MHz", "0603", "AVDD", "AVDD_U2", "BLM18PG601SN1D")

# MCU module
part("U3", "Seeed Studio XIAO ESP32-S3", "XIAO SMD module", "113991114")
for pin, net in {"D0": "VBAT_SENSE", "D1": "ADS_DRDY", "D2": "ADS_NRST", "D3": "ADS_CS", "D4": "SD_SCK",
                 "D5": "SD_MOSI", "D6": "SD_CS", "D7": "SD_MISO", "D8": "ADS_SCLK", "D9": "ADS_MISO",
                 "D10": "ADS_MOSI", "3V3": "3V3", "GND": "GND", "BAT+": "VBAT", "BAT-": "GND"}.items():
    c("U3", pin, net)
NC.add(("U3", "5V"))
res("10k", "ADS_NRST", "GND", note="keeps the AFE powered down until firmware starts")
res("10k", "ADS_CS", "DVDD")
res("1M 1%", "VBAT", "VBAT_SENSE"); res("1M 1%", "VBAT_SENSE", "GND"); cap("100nF", "VBAT_SENSE")

# microSD (SPI mode) on its own bus
part("J3", "microSD push-push socket", "Molex 104031-0811", "104031-0811")
for pin, net in {"DAT3_CS": "SD_CS", "CMD_DI": "SD_MOSI", "VDD": "3V3", "CLK": "SD_SCK", "VSS": "GND",
                 "DAT0_DO": "SD_MISO", "DAT1": "SD_D1", "DAT2": "SD_D2", "SHELL": "GND"}.items():
    c("J3", pin, net)
NC.add(("J3", "DET"))
res("10k", "SD_CS", "3V3"); res("10k", "SD_D1", "3V3"); res("10k", "SD_D2", "3V3"); res("10k", "SD_MISO", "3V3")
cap("10uF X5R 10V", "3V3", package="0603"); cap("100nF", "3V3")

# ---------------------------------------------------------------- checks
errors = []
for ref in ("U1", "U2"):
    used = {p for net in nets.values() for r, p in net if r == ref} | {p for r, p in NC if r == ref}
    missing = sorted(set(map(str, range(1, 65))) - used, key=int)
    if missing:
        errors.append(f"{ref}: unconnected pins {missing}")
used_j1 = {p for net in nets.values() for r, p in net if r == "J1"}
if used_j1 != set(map(str, range(1, 41))):
    errors.append("J1 pins incomplete")
for net, nodes in nets.items():
    if len(nodes) < 2:
        errors.append(f"net {net} has a single node {nodes}")
    if len(set(nodes)) != len(nodes):
        errors.append(f"net {net} has duplicate nodes")
for pod in range(16):
    for pol in "PN":
        assert len(nets[f"E{pod}_{pol}"]) == 2
assert not errors, "\n".join(errors)

os.makedirs("out", exist_ok=True)
with open("out/netlist.csv", "w", newline="") as f:
    w = csv.writer(f); w.writerow(["net", "ref", "pin", "pin_name"])
    for net in sorted(nets):
        for r, p in nets[net]:
            w.writerow([net, r, p, ADS_PINS[int(p)] if r in ("U1", "U2") else ""])
    for r, p in sorted(NC):
        w.writerow(["(no connect)", r, p, ADS_PINS[int(p)] if r in ("U1", "U2") else ""])
groups = collections.defaultdict(list)
for ref, (value, package, mpn, note) in parts.items():
    groups[(value, package, mpn)].append(ref)
with open("out/bom.csv", "w", newline="") as f:
    w = csv.writer(f); w.writerow(["qty", "value", "package", "mpn", "refs"])
    for (value, package, mpn), refs in sorted(groups.items(), key=lambda kv: kv[1][0]):
        w.writerow([len(refs), value, package, mpn, " ".join(refs)])
with open("out/netlist.txt", "w") as f:
    for net in sorted(nets):
        f.write(f"{net:14s} " + "  ".join(f"{r}.{p}" for r, p in nets[net]) + "\n")
print(f"OK: {len(parts)} parts, {len(nets)} nets, checks passed")
