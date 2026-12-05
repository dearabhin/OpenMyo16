#!/usr/bin/env python3
"""Parametric enclosures (CadQuery). `python cad.py` writes STL, 3MF and STEP into out/.

Axes: x around the wrist, y along the forearm, z away from the skin (z = 0 is the skin face).
Edit the parameters below to match the pogo pins you actually buy, then regenerate.
"""
import os
import cadquery as cq

# ---- parameters (mm) --------------------------------------------------------
PIN_DY = 10.0            # sense pins at +-10 mm -> 20 mm centre to centre; bias pin at 0
PIN_BORE = 1.60          # press-fit bore for the pogo barrel (barrel dia + ~0.05)
HEAD_CBORE_D = 3.4       # skin-side counterbore for a round electrode head (0 to disable)
HEAD_CBORE_H = 0.6
POD_W, POD_L = 9.4, 28.0 # pod footprint: must stay below the smallest 10.6 mm pitch
BASE_H, CAP_H = 3.2, 3.8
FLEX_POCKET = 0.8        # depth for flex (0.13) + FR4 stiffener (0.4) + clearance
TRUNK_HW = 7.5           # half-width of the trunk channel (flex trunk is +-7.2)
BAR_HW, BAR_HL = 2.05, 11.9
PEG_D, PEG_H = 1.5, 1.0
PEGS = [(sx * 3.3, sy * 9.5) for sx in (-1, 1) for sy in (-1, 1)]
CORD_D, CORD_Y, CORD_Z = 2.4, 12.3, 2.1     # 2 mm elastic cord; z measured from the cap underside
SIZES = {"S": 11.0, "M": 12.5, "L": 14.0, "XL": 15.0}   # flex pod pitch per band size
# capsule
CAPS_X, CAPS_Y, WALL = 42.0, 36.0, 1.6
CAV_H = 11.5             # room above the slab: bottom parts 2.2, PCB 1.0, XIAO 4, battery 4.3
PCB_SEAT = 2.2           # PCB underside sits this far above the slab
LID_T, LID_LIP = 1.4, 1.2
USB_W, USB_H, USB_Z = 9.6, 3.8, 4.6         # USB-C window in the +x wall; USB_Z from slab top to window centre
TAIL_SLOT = (2.0, 21.6)                     # x, y size of the slot the flex tail comes up through


def pod_base():
    b = cq.Workplane("XY").box(POD_W, POD_L, BASE_H, centered=(True, True, False))
    b = b.edges("|Z").fillet(1.2).faces("<Z").edges().fillet(1.0)
    cut = (cq.Workplane("XY").workplane(offset=BASE_H - FLEX_POCKET)
           .box(POD_W + 1, 2 * TRUNK_HW, FLEX_POCKET + 1, centered=(True, True, False))
           .union(cq.Workplane("XY").workplane(offset=BASE_H - FLEX_POCKET)
                  .box(2 * BAR_HW, 2 * BAR_HL, FLEX_POCKET + 1, centered=(True, True, False))))
    b = b.cut(cut)
    for y in (-PIN_DY, 0, PIN_DY):
        b = b.cut(cq.Workplane("XY").center(0, y).circle(PIN_BORE / 2).extrude(BASE_H))
        if HEAD_CBORE_D:
            b = b.cut(cq.Workplane("XY").center(0, y).circle(HEAD_CBORE_D / 2).extrude(HEAD_CBORE_H))
    for x, y in PEGS:
        b = b.union(cq.Workplane("XY").workplane(offset=BASE_H).center(x, y).circle(PEG_D / 2).extrude(PEG_H))
    return b


def _cap_features(body, x0, z0):
    """Cut what every pod needs from the part sitting on top of it (cap or capsule slab)."""
    for x, y in PEGS:
        body = body.cut(cq.Workplane("XY").workplane(offset=z0).center(x0 + x, y)
                        .circle(PEG_D / 2 + 0.1).extrude(PEG_H + 0.2))
    relief = (cq.Workplane("XY").workplane(offset=z0).center(x0, 0)
              .box(2 * BAR_HW, 2 * BAR_HL, 0.8, centered=(True, True, False)))   # solder fillets, pin tails
    return body.cut(relief)


def _cord_bores(body, length, z0):
    for sy in (-1, 1):
        bore = (cq.Workplane("YZ").workplane(offset=-length / 2 - 1).center(sy * CORD_Y, z0 + CORD_Z)
                .circle(CORD_D / 2).extrude(length + 2))
        body = body.cut(bore)
    return body


def pod_cap():
    c = cq.Workplane("XY").box(POD_W, POD_L, CAP_H, centered=(True, True, False))
    c = c.edges("|Z").fillet(1.2).faces(">Z").edges().fillet(0.8)
    return _cord_bores(_cap_features(c, 0.0, 0.0), POD_W, 0.0)


def capsule_base(pitch):
    h = CAP_H + CAV_H
    b = cq.Workplane("XY").box(CAPS_X, CAPS_Y, h, centered=(True, True, False)).edges("|Z").fillet(3.0)
    cav = (cq.Workplane("XY").workplane(offset=CAP_H)
           .box(CAPS_X - 2 * WALL, CAPS_Y - 2 * WALL, CAV_H + 1, centered=(True, True, False))
           .edges("|Z").fillet(1.6))
    b = b.cut(cav)
    for sy in (-1, 1):                       # rails the PCB rests on
        rail = (cq.Workplane("XY").workplane(offset=CAP_H)
                .center(0, sy * (CAPS_Y / 2 - WALL - 0.6)).box(CAPS_X - 2 * WALL - 9, 1.2, PCB_SEAT, centered=(True, True, False)))
        b = b.union(rail)
    for sx in (-1, 1):                       # corner posts for the M2 lid screws
        for sy in (-1, 1):
            cx, cy = sx * (CAPS_X / 2 - WALL - 1.9), sy * (CAPS_Y / 2 - WALL - 1.9)
            post = (cq.Workplane("XY").workplane(offset=CAP_H).center(cx, cy)
                    .box(3.8, 3.8, CAV_H - LID_LIP, centered=(True, True, False)))
            b = b.union(post).cut(cq.Workplane("XY").workplane(offset=CAP_H + 2.0).center(cx, cy)
                                  .circle(0.85).extrude(CAV_H))
    for k in (-1, 0, 1):                     # the capsule replaces the caps of pods 0, 1, 2
        b = _cap_features(b, k * pitch, 0.0)
    b = _cord_bores(b, CAPS_X, 0.0)
    sx, sy = TAIL_SLOT                       # flex tail comes up just outside pod 0
    slot_x = -pitch - POD_W / 2 - sx / 2 + 0.3
    slot_x = max(slot_x, -CAPS_X / 2 + WALL + sx / 2)
    b = b.cut(cq.Workplane("XY").center(slot_x, 0).box(sx, sy, CAP_H + 1, centered=(True, True, False)))
    usb = (cq.Workplane("YZ").workplane(offset=CAPS_X / 2 - WALL - 1).center(0, CAP_H + USB_Z)
           .rect(USB_W, USB_H).extrude(WALL + 2))
    return b.cut(usb.edges("|X").fillet(1.2))


def capsule_lid():
    lid = (cq.Workplane("XY").box(CAPS_X, CAPS_Y, LID_T, centered=(True, True, False))
           .edges("|Z").fillet(3.0).faces(">Z").edges().fillet(0.6))
    lip = (cq.Workplane("XY").workplane(offset=-LID_LIP)
           .box(CAPS_X - 2 * WALL - 0.4, CAPS_Y - 2 * WALL - 0.4, LID_LIP, centered=(True, True, False))
           .edges("|Z").fillet(1.4))
    inner = (cq.Workplane("XY").workplane(offset=-LID_LIP)
             .box(CAPS_X - 2 * WALL - 2.8, CAPS_Y - 2 * WALL - 2.8, LID_LIP, centered=(True, True, False)))
    lid = lid.union(lip.cut(inner))
    for sx in (-1, 1):
        for sy in (-1, 1):
            cx, cy = sx * (CAPS_X / 2 - WALL - 1.9), sy * (CAPS_Y / 2 - WALL - 1.9)
            lid = lid.cut(cq.Workplane("XY").workplane(offset=-LID_LIP).center(cx, cy).box(4.4, 4.4, LID_LIP, centered=(True, True, False)))
            lid = lid.cut(cq.Workplane("XY").workplane(offset=-LID_LIP).center(cx, cy).circle(1.15).extrude(LID_LIP + LID_T))
    return lid


def ulna_bridge():
    """Rides on the two cords across the un-instrumented gap; arched so nothing presses on the ulna head."""
    b = cq.Workplane("XY").box(8.0, POD_L, 5.2, centered=(True, True, False)).edges("|Z").fillet(1.5)
    arch = cq.Workplane("YZ").workplane(offset=-6).center(0, -16.0).circle(18.5).extrude(12)
    b = b.cut(arch)
    for sy in (-1, 1):
        b = b.cut(cq.Workplane("YZ").workplane(offset=-6).center(sy * CORD_Y, 3.6).circle(CORD_D / 2).extrude(12))
    return b


if __name__ == "__main__":
    out = os.path.join(os.path.dirname(os.path.abspath(__file__)), "out")
    os.makedirs(out, exist_ok=True)
    parts = {"pod_base": pod_base(), "pod_cap": pod_cap(), "capsule_lid": capsule_lid(), "ulna_bridge": ulna_bridge()}
    for name, pitch in SIZES.items():
        parts[f"capsule_base_{name}"] = capsule_base(pitch)
    for name, wp in parts.items():
        solid = wp.val()
        assert solid.isValid(), name
        bb = solid.BoundingBox()
        for ext in ("stl", "3mf", "step"):
            cq.exporters.export(wp, os.path.join(out, f"{name}.{ext}"))
        print(f"{name:18s} {bb.xlen:6.1f} x {bb.ylen:5.1f} x {bb.zlen:5.1f} mm   volume {solid.Volume() / 1000:5.2f} cm3")
