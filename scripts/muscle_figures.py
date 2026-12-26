"""Draws the muscle tests (Coaching › Mes tests): writes app/templates/partials/_muscle_figures.html.

Each test is two poses, side by side: the start and the end of a movement, or the position to hold and the moment to
stop. A pose is a set of joints; the limbs are tapered shapes between them, at human proportions (100 units tall). The
muscle at work is in the accent colour. Run after changing a pose: python scripts/muscle_figures.py
"""
import math
from pathlib import Path

OUT = Path(__file__).resolve().parent.parent / 'app/templates/partials/_muscle_figures.html'
GROUND = 108
THIGH = SHIN = 24
UPPER = 17
FORE = 16


def n(v):
    return f'{v:.1f}'.rstrip('0').rstrip('.')


def pt(p):
    return f'{n(p[0])} {n(p[1])}'


def toward(a, b, d):
    k = d / (math.dist(a, b) or 1)
    return a[0] + (b[0] - a[0]) * k, a[1] + (b[1] - a[1]) * k


def along(a, b, t, off=0.0):
    """The point at t of a→b, `off` to the left of the direction (screen axes, y down)."""
    dx, dy = b[0] - a[0], b[1] - a[1]
    k = math.hypot(dx, dy) or 1
    return a[0] + dx * t + dy / k * off, a[1] + dy * t - dx / k * off


def joint(a, b, l1, l2, side):
    """The knee or elbow between a and b, on the given side (1 or -1) of a→b."""
    d = min(math.dist(a, b), l1 + l2 - .01)
    x = (l1 * l1 - l2 * l2 + d * d) / (2 * d)
    return along(a, toward(a, b, d), x / d, side * math.sqrt(max(l1 * l1 - x * x, 0)))


def taper(a, b, ra, rb):
    """The outline of two circles and their outer tangents."""
    d = math.dist(a, b)
    base, spread = math.atan2(b[1] - a[1], b[0] - a[0]), math.acos(max(-1, min(1, (ra - rb) / d)))

    def on(c, r, ang):
        return c[0] + r * math.cos(ang), c[1] + r * math.sin(ang)
    big = int(ra > rb)
    return (f'M{pt(on(a, ra, base + spread))}A{n(ra)} {n(ra)} 0 {big} 1 {pt(on(a, ra, base - spread))}'
            f'L{pt(on(b, rb, base - spread))}A{n(rb)} {n(rb)} 0 {1 - big} 1 {pt(on(b, rb, base + spread))}Z')


def path(cls, d):
    return f'<path class="{cls}" d="{d}"/>'


def leg(hip, ankle, knee_side, foot, far=False, calf=True, bare=False):
    """Thigh, shin with its calf, shorts and shoe. `foot`: heel, ball and toe points."""
    knee = joint(hip, ankle, THIGH, SHIN, knee_side)
    skin = 'is-far' if far else 'is-skin'
    out = [path(skin, taper(knee, ankle, 4, 2.5))]
    if calf:
        # the calf stands behind the shin: away from the side the knee points to
        c = along(knee, ankle, .32, -knee_side * 1.6)
        out.append(path(skin, taper(c, along(knee, ankle, .66, -knee_side * .4), 3.9, 2.7)))
    out.append(path(skin, taper(hip, knee, 6.6, 4.1)))
    out.append(path('is-shorts-far' if far else 'is-shorts', taper(hip, along(hip, knee, .52), 7, 6)))
    heel, ball, toe = foot
    out.append(path(skin if bare else 'is-shoe', taper(heel, ball, 2.7, 2.2) + taper(ball, toe, 2.2, 1.7)
                    + taper(ankle, heel, 2.7, 2.6) + taper(ankle, ball, 2.7, 2)))
    return out, knee


def arm(shoulder, hand, elbow_side, far=False, l1=UPPER, l2=FORE):
    elbow = joint(shoulder, hand, l1, l2, elbow_side)
    skin = 'is-far' if far else 'is-skin'
    return [path(skin, taper(elbow, hand, 2.7, 1.9)),
            path(skin, taper(toward(elbow, hand, l2), toward(elbow, hand, l2 + 3), 2.2, 1.8)),
            path(skin, taper(shoulder, elbow, 3.6, 2.8)),
            path('is-shirt-far' if far else 'is-shirt', taper(shoulder, along(shoulder, elbow, .5), 4.3, 3.8))]


def torso(shoulder, hip, front):
    """Chest, waist and pelvis; `front` is the side the chest faces (1 or -1 of shoulder→hip)."""
    chest, waist = along(shoulder, hip, .24, front * 1.2), along(shoulder, hip, .68, front * .3)
    return [path('is-shirt', taper(shoulder, chest, 5, 7.4) + taper(chest, waist, 7.4, 5.9)
                 + taper(waist, hip, 5.9, 6.6)),
            path('is-shorts', taper(along(shoulder, hip, .9), hip, 6.3, 7))]


def head(shoulder, center, face):
    """Neck, head, hair and nose; `face` is the angle the eyes look to, in degrees (0 = right, 90 = down)."""
    a = math.radians(face)

    def at(r, da):
        return center[0] + r * math.cos(a + da), center[1] + r * math.sin(a + da)
    # the top of the head is a quarter turn from the face, away from the neck
    up = 1 if math.dist(at(6, math.pi / 2), shoulder) > math.dist(at(6, -math.pi / 2), shoulder) else -1
    brow, nape = at(6.7, up * .75), at(6.7, up * 3.5)
    return [path('is-skin', taper(shoulder, center, 3.4, 3)),
            path('is-skin', taper(center, at(1.2, -up * .9), 6.4, 5.4) + taper(at(5, 0), at(7, -up * .12), 1.5, .8)),
            path('is-hair', f'M{pt(brow)}A6.7 6.7 0 0 {1 if up > 0 else 0} {pt(nape)}'
                            f'Q{pt(at(2.2, up * 2.6))} {pt(brow)}Z')]


def muscle(a, b, t0, t1, off, width):
    """A spindle along a→b, from t0 to t1, `off` from the bone."""
    p, q = along(a, b, t0, off), along(a, b, t1, off)
    c1, c2 = along(p, q, .4, width), along(p, q, .45, -width)
    return path('is-muscle', f'M{pt(p)}Q{pt(c1)} {pt(q)}Q{pt(c2)} {pt(p)}Z')


def flat(ankle, way=1):
    """A foot flat on the ground, toes to the right (1) or the left (-1)."""
    y = ankle[1] + 2.4
    return (ankle[0] - 2.5 * way, y - .3), (ankle[0] + 7 * way, y + .3), (ankle[0] + 10.5 * way, y + .8)


def turned(ankle, angle, bend=0):
    """A foot in the air: toes toward `angle` (degrees)."""
    a = math.radians(angle)
    side = (math.cos(a), math.sin(a))
    down = (-side[1], side[0]) if bend >= 0 else (side[1], -side[0])
    return tuple((ankle[0] + side[0] * f + down[0] * d, ankle[1] + side[1] * f + down[1] * d)
                 for f, d in ((-2.5, 2), (7, 2.6), (10.5, 2.8)))


def ground(x0=6, x1=154):
    return path('is-ground', f'M{x0} {GROUND + 1.5}H{x1}')


def arrow(a, b):
    ang = math.atan2(b[1] - a[1], b[0] - a[0])
    ends = [(b[0] - 5 * math.cos(ang + s), b[1] - 5 * math.sin(ang + s)) for s in (.6, -.6)]
    return path('is-move', f'M{pt(a)}L{pt(b)}M{pt(ends[0])}L{pt(b)}L{pt(ends[1])}')


def prop(d):
    return path('is-prop', d)


def calf(up):
    lift = 8 if up else 0
    ankle, hip, sh = (72, 103 - lift), (71, 55.5 - lift), (72, 25.5 - lift)
    foot = ((68.5, 105 - lift), (79, GROUND - 1.2), (82.5, GROUND - .6)) if up else flat(ankle)
    far, _ = leg(hip, (57, 84 - lift), 1, turned((57, 84 - lift), 75), far=True, bare=True)
    near, knee = leg(hip, ankle, 1, foot, bare=True)
    out = [ground(), prop(f'M108 6H113V{GROUND + 1}H108Z'), *arm(sh, (104, 28 - lift), -1, far=True), *far, *near,
           muscle(knee, ankle, .02, .72, -3.3, 5.5), *torso(sh, hip, 1), *head(sh, (73.5, 12.5 - lift), 0),
           *arm(sh, (104.5, 33 - lift), -1)]
    if up:
        out.append(arrow((48, 104), (48, 88)))
    return out


def bridge(up):
    ankle = (107, 69.5)
    sh, hip = ((37, 101), (65.2, 90.5)) if up else ((40, 101), (70, 101))
    top = (hip[0] + 3, hip[1] - 47)
    far, _ = leg(hip, top, 1, turned(top, 0, -1), far=True)
    near, knee = leg(hip, ankle, 1, ((107.5, 71.5), (111.5, 62.5), (112.5, 59)))
    out = [ground(), prop(f'M101 75H143V80H101ZM105 80H109V{GROUND + 1}H105ZM135 80H139V{GROUND + 1}H135Z'),
           *far, *torso(sh, hip, 1), *near, muscle(hip, knee, .12, .95, -3, 5.5), *head(sh, (sh[0] - 13, 101.3), -90),
           *arm(along(sh, hip, .08, 2), along(sh, hip, .3, 9), 1, l1=13, l2=11)]
    if up:
        out.append(arrow((82, 106), (82, 95)))
    return out


def arc(x):
    """The flight, one curve across the two drawings: the second shows it 160 further."""
    return f'M{88 - x} 22Q{168 - x} -26 {244 - x} 18'


def hop(land):
    if not land:
        ankle, hip, sh = (40, 103), (52, 58), (62, 30)
        far, _ = leg(hip, (66, 86), 1, turned((66, 86), 40), far=True)
        near, knee = leg(hip, ankle, 1, ((37, 102.5), (47, 106.8), (50.5, 107.4)))
        return [ground(), *arm(sh, (88, 44), -1, far=True), *far, *near, muscle(hip, knee, .15, .92, 2.6, 5.5),
                muscle(knee, ankle, .04, .7, -3.2, 5), *torso(sh, hip, 1), *head(sh, (67.5, 18.5), 5),
                *arm(sh, (36, 46), -1), path('is-move is-dash', arc(0)),
                path('is-measure', f'M51 {GROUND + 7}H160M51 {GROUND + 4}V{GROUND + 10}')]
    ankle, hip, sh = (98, 103), (88, 67), (101, 40)
    far, _ = leg(hip, (66, 88), 1, turned((66, 88), 100), far=True)
    near, knee = leg(hip, ankle, 1, flat(ankle))
    return [ground(), *arm(sh, (124, 50), 1, far=True), *far, *near, muscle(hip, knee, .15, .92, 2.6, 5.5),
            muscle(knee, ankle, .04, .7, -3.2, 5), *torso(sh, hip, 1), *head(sh, (107, 28.5), 8),
            *arm(sh, (76, 48), -1), path('is-move is-dash', arc(160)),
            path('is-move', 'M76.5 18.5L84 18L81.5 11'),
            path('is-measure', f'M0 {GROUND + 7}H94M94 {GROUND + 4}V{GROUND + 10}')]


def side(stop):
    sh, ankle = (46, 83), (124, 102.5)
    hip = (74, 100.5) if stop else along(sh, ankle, 30 / math.dist(sh, ankle))
    foot = ((125, 105), (131, 101), (133.5, 98))
    far, _ = leg(hip, ankle, 1, foot, far=True, calf=False)
    near, _ = leg((hip[0], hip[1] - 1.5), (ankle[0] - 1, ankle[1] - 3), 1,
                  tuple((x - 1, y - 3) for x, y in foot), calf=False)
    out = [ground(), *arm((sh[0], sh[1] + 1), (58, 105.5), -1, l1=19, l2=13), *far, *near, *torso(sh, hip, 1),
           muscle(sh, hip, .3, 1.02, -3, 6), *head(sh, (33.5, 79.5) if not stop else (34, 77.5), 90),
           *arm((sh[0] + 1, sh[1] - 3), (hip[0] - 1, hip[1] - 6), 1, l1=16, l2=15)]
    if stop:
        out.append(path('is-stop', 'M80 78V88M76.5 84.5L80 88L83.5 84.5'))
    else:
        out.append(path('is-guide', f'M{pt(along(sh, ankle, -.25, 13))}L{pt(along(sh, ankle, 1.05, 13))}'))
    return out


def extensor(stop):
    hip = (74, 61)
    a = math.radians(24 if stop else 0)
    sh = (hip[0] - 30 * math.cos(a), hip[1] + 30 * math.sin(a))
    hd = (sh[0] - 13 * math.cos(a), sh[1] + 13 * math.sin(a) + .5)
    near, _ = leg(hip, (121.5, 63.5), 1, ((122, 61), (131, 65), (134, 66)))
    cross = along(sh, hip, .3, -8)
    out = [ground(), prop(f'M70 69H146V75H70ZM80 75H84V{GROUND + 1}H80ZM132 75H136V{GROUND + 1}H132Z'),
           path('is-guide', 'M20 61H60') if stop else path('is-guide', 'M20 50H64'), *near, *torso(sh, hip, -1),
           muscle(sh, hip, .15, 1.05, 3.6, 5), *head(sh, hd, 90 - math.degrees(a)),
           *arm(along(sh, hip, .05, -1), cross, -1, l1=13, l2=11), path('is-strap', 'M112 58.5V70')]
    if stop:
        out.append(path('is-stop', 'M18 64V74M14.5 70.5L18 74L21.5 70.5'))
    return out


def flexor(stop):
    hip, ankle = (72, 100.5), (109, 103)
    a = math.radians(46 if stop else 60)
    sh = (hip[0] - 30 * math.cos(a), hip[1] - 30 * math.sin(a))
    hd = (sh[0] - 12.5 * math.cos(a + .12), sh[1] - 12.5 * math.sin(a + .12))
    near, _ = leg(hip, ankle, 1, flat(ankle))
    b = math.radians(60)
    foot = (hip[0] - 15.5, GROUND + 1)
    board = (foot[0] - 56 * math.cos(b), foot[1] - 56 * math.sin(b))
    out = [ground(), path('is-board', f'M{pt(foot)}L{pt(board)}'), *near, *torso(sh, hip, 1),
           muscle(sh, hip, .3, .98, 4, 5), *head(sh, hd, math.degrees(a) - 78),
           *arm(along(sh, hip, .06, 1), along(sh, hip, .3, 8), -1, l1=13, l2=11),
           path('is-strap', 'M113 99.5V108')]
    if stop:
        out.append(path('is-stop', 'M66 58L56 62M59.5 57.5L56 62L61.5 64'))
    else:
        out.append(arrow((36, 92), (25, 92)))
    return out


def step(up):
    """Calf raises on the edge of a step, a bag on the back."""
    lift = 8 if up else -5
    ankle, hip, sh = (72, 85 - lift), (71, 37.5 - lift), (72, 7.5 - lift)
    foot = ((68, 87 - lift), (79, 88.6), (83, 89))
    free = (56, 66 - lift)
    far, _ = leg(hip, free, 1, turned(free, 75), far=True)
    near, knee = leg(hip, ankle, 1, foot)
    out = [ground(), prop(f'M76 91H134V{GROUND + 1}H76Z'), prop('M116 -14H121V91H116Z'),
           *arm(sh, (112, 10 - lift), -1, far=True), *far, *near,
           muscle(knee, ankle, .02, .72, -3.3, 5.5), *torso(sh, hip, 1), *head(sh, (73.5, -5.5 - lift), 0),
           path('is-shoe', taper((62, 13 - lift), (63, 28 - lift), 6, 6.5)), *arm(sh, (112.5, 15 - lift), -1)]
    out.append(arrow((46, 98), (46, 82)) if up else arrow((46, 82), (46, 98)))
    return out


def split(down):
    """The split squat, a weight in each hand."""
    front, back = (100, 103), (50, 100)
    hip, sh, hd = ((74, 80), (75, 50), (76.5, 37)) if down else ((74, 62), (75, 32), (76.5, 19))
    toes = ((48, 97.5), (53.5, 104.5), (57, 105.5))
    far, _ = leg(hip, back, 1, toes, far=True)
    near, knee = leg(hip, front, 1, flat(front))
    hand = (sh[0] + 3, sh[1] + 31)
    bell = path('is-shoe', taper((hand[0] - 5, hand[1] + 3), (hand[0] + 5, hand[1] + 3), 3.4, 3.41))
    out = [ground(), *far, *near, muscle(hip, knee, .2, .95, 2.6, 5.5), *torso(sh, hip, 1), *head(sh, hd, 0),
           *arm(sh, hand, -1), bell]
    out.append(arrow((122, 62), (122, 80)) if down else arrow((122, 80), (122, 62)))
    return out


def hinge(down):
    """The single-leg hip hinge, a weight in the hand."""
    ankle = (76, 103)
    if down:
        hip, sh, far_ankle, hand = (66, 58), (94, 47), (21, 49), (93, 79)
        hd, look, far_foot = (106, 41), 40, turned((21, 49), 100)
    else:
        hip, sh, far_ankle, hand = (74, 55.5), (75, 25.5), (66, 101), (80, 57)
        hd, look, far_foot = (76.5, 12.5), 0, turned((66, 101), 35)
    far, _ = leg(hip, far_ankle, 1, far_foot, far=True)
    near, knee = leg(hip, ankle, 1, flat(ankle))
    out = [ground(), *far, *near, muscle(hip, knee, .1, .95, -3.2, 5.5), *torso(sh, hip, 1), *head(sh, hd, look),
           *arm(sh, hand, -1),
           path('is-shoe', taper((hand[0] - 5, hand[1] + 3), (hand[0] + 5, hand[1] + 3), 3.4, 3.41))]
    if down:
        out.append(arrow((122, 34), (122, 48)))
    return out


def squat(down):
    """The back squat, a bar on the shoulders (its plate seen from the side)."""
    ankle = (78, 103)
    hip, sh, hd, look = ((60, 79), (84, 54), (92, 43), 25) if down else ((76, 55.5), (77, 25.5), (78.5, 12.5), 0)
    far, _ = leg(hip, (ankle[0] - 5, ankle[1] - 1), 1, flat((ankle[0] - 5, ankle[1] - 1)), far=True)
    near, knee = leg(hip, ankle, 1, flat(ankle))
    bar = (sh[0] - 5, sh[1] - 1)
    out = [ground(), *far, *near, muscle(hip, knee, .2, .95, 2.6, 5.5), *torso(sh, hip, 1), *head(sh, hd, look),
           path('is-shoe', taper(bar, (bar[0] + .01, bar[1]), 8, 8)), path('is-far', taper(bar, (bar[0] + .01, bar[1]), 1.6, 1.6)),
           *arm(sh, (bar[0] + 9, bar[1] + 2), 1)]
    out.append(arrow((126, 58), (126, 76)) if down else arrow((126, 76), (126, 58)))
    return out


def stepdown(down):
    """The slow step-down: one leg lowers the body from a step until the other heel touches the ground."""
    ankle = (70, 85)
    hip, sh, hd, look = ((62, 50), (72, 21), (76, 8.5), 15) if down else ((69, 37.5), (70, 7.5), (71.5, -5.5), 0)
    free = (94, 105.5) if down else (88, 86)
    far, _ = leg(hip, free, 1, turned(free, -18), far=True)
    near, knee = leg(hip, ankle, 1, flat(ankle))
    hand = (sh[0] + 22, sh[1] + 20) if down else (sh[0] + 3, sh[1] + 31)
    out = [ground(), prop(f'M40 88.5H84V{GROUND + 1}H40Z'), *far, *near, muscle(hip, knee, .2, .95, 2.6, 5.5),
           *torso(sh, hip, 1), *head(sh, hd, look), *arm(sh, hand, -1)]
    if down:
        out.append(arrow((122, 70), (122, 98)))
    return out


def nordic(down):
    """Kneeling, ankles held, the body lowered straight from the knees."""
    knee, a = (62, 103), math.radians(38 if down else 84)
    hip = (knee[0] + THIGH * math.cos(a), knee[1] - THIGH * math.sin(a))
    sh = (hip[0] + 30 * math.cos(a), hip[1] - 30 * math.sin(a))
    hd = (sh[0] + 13 * math.cos(a), sh[1] - 13 * math.sin(a))
    ankle = (knee[0] - SHIN, 104)
    hand = (sh[0] + 13, sh[1] + 20) if down else (sh[0] + 14, sh[1] + 17)
    heel = ((ankle[0] - 1, ankle[1] - 2), (ankle[0] - 7, ankle[1] + 2), (ankle[0] - 10, ankle[1] + 2.6))
    out = [ground(), path('is-skin', taper(knee, ankle, 4, 2.5)),
           path('is-skin', taper(along(knee, ankle, .32, 1), along(knee, ankle, .66), 3.9, 2.7)),
           path('is-shoe', taper(heel[0], heel[1], 2.6, 2.2) + taper(heel[1], heel[2], 2.2, 1.7)
                + taper(ankle, heel[1], 2.6, 2)),
           path('is-skin', taper(hip, knee, 6.6, 4.1)), path('is-shorts', taper(hip, along(hip, knee, .52), 7, 6)),
           muscle(hip, knee, .1, .95, -3.2, 5.5), *torso(sh, hip, 1), *head(sh, hd, 90 - math.degrees(a)),
           *arm(sh, hand, -1), path('is-strap', f'M{n(ankle[0] + 3)} 96V{GROUND}')]
    if down:
        out.append(path('is-move is-dash', 'M80 34Q104 38 118 52'))
        out.append(path('is-move', 'M111 50.5L118 52L117 45'))
    return out


def birddog(out_):
    """On hands and knees, then the opposite arm and leg held out."""
    hip, sh = (58, 75), (88, 73)
    hd = (100.5, 69)
    near_knee, far_hand = (58, 103), (90, 105)

    def kneeling(far):
        skin = 'is-far' if far else 'is-skin'
        toe = (near_knee[0] - 23, 104.5)
        return [path(skin, taper(near_knee, toe, 4, 2.5)), path('is-shoe', taper(toe, (toe[0] - 7, 106), 2.6, 1.8)),
                path(skin, taper(hip, near_knee, 6.6, 4.1)),
                path('is-shorts-far' if far else 'is-shorts', taper(hip, along(hip, near_knee, .5), 7, 6))]
    out = [ground(), *arm(sh, far_hand, 1, far=True, l2=17), *kneeling(True)]
    if out_:
        near, _ = leg(hip, (10.5, 73), -1, turned((10.5, 73), 100))
        out += [*near, *torso(sh, hip, -1), muscle(sh, hip, .15, 1.05, -3.6, 5), *head(sh, hd, 50)]
        # the arm held out is the far one: the near one stays on the ground
        out = [ground(), *arm(sh, (120, 66), 1, far=True), *kneeling(True), *out[len(out) - len(near) - 7:]]
        out += arm(sh, far_hand, 1, l2=17)
        out.append(path('is-guide', 'M12 60H122'))
        return out
    return [*out, *kneeling(False), *torso(sh, hip, -1), muscle(sh, hip, .15, 1.05, -3.6, 5), *head(sh, hd, 50),
            *arm(sh, far_hand, 1, l2=17)]


# key, top of the frame, drawing, its two captions
FIGURES = (('calf', -7, calf, 'Départ', 'En haut'), ('bridge', 34, bridge, 'Départ', 'En haut'),
           ('hop', -7, hop, 'Départ', 'Arrivée'), ('side', 56, side, 'Tiens', 'Stop'),
           ('extensor', 40, extensor, 'Tiens', 'Stop'), ('flexor', 46, flexor, 'Tiens', 'Stop'),
           # the exercises (services/muscles.EXERCISES) that no test already draws
           ('step', -28, step, 'En bas', 'En haut'), ('hinge', -2, hinge, 'Départ', 'En bas'),
           ('split', 4, split, 'En haut', 'En bas'), ('squat', -7, squat, 'En haut', 'En bas'),
           ('stepdown', -28, stepdown, 'En haut', 'En bas, lentement'),
           ('nordic', 8, nordic, 'Départ', 'Descends'), ('birddog', 48, birddog, 'Départ', 'Tiens'))


def build():
    out = ['{#- Written by scripts/muscle_figures.py: change the poses there. '
           'Decorative: the text beside it says the same. -#}',
           '{% macro figure(key) %}', '<div class="pf-muscle-figs" aria-hidden="true">']
    for i, (key, top, draw, first, second) in enumerate(FIGURES):
        out.append(f"{{% {'elif' if i else 'if'} key == '{key}' %}}")
        for end, label in ((False, first), (True, second)):
            tone = ' class="is-stop"' if label == 'Stop' else ''
            out.append(f'<div><svg class="pf-muscle-fig" viewBox="0 {top} 160 {120 - top}" '
                       f'width="160" height="{120 - top}" focusable="false">'
                       + ''.join(draw(end)) + f'</svg><span{tone}>{label}</span></div>')
    out += ['{% endif %}', '</div>', '{% endmacro %}', '']
    return '\n'.join(out)


if __name__ == '__main__':
    OUT.write_text(build(), encoding='utf-8')
