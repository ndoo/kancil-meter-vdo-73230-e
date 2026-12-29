"""Components, placement and pin-to-net map for the VDO 73230E flex (rev B).

Pin nets come from the rev A copper connectivity (tools/netextract.py) and
the silkscreen labels. Lamp pad 1 is the positive side throughout.
"""
import math

LIB = 'kancil-meter'

# connector B: finger axis of B10 meets the tongue edge (see conn_b_origin)
B_ANGLE = 11.0


def conn_b_origin():
    u = (math.cos(math.radians(B_ANGLE)), math.sin(math.radians(B_ANGLE)))
    v = (-math.sin(math.radians(B_ANGLE)), math.cos(math.radians(B_ANGLE)))
    p0 = (245.91215, 102.545207)      # point on the tongue edge line
    tip = (245.319, 101.666)          # rev A B10 finger tip centre
    # tip + t*v on the edge line p0 + s*u
    a = [[v[0], -u[0]], [v[1], -u[1]]]
    b = [p0[0] - tip[0], p0[1] - tip[1]]
    det = a[0][0] * a[1][1] - a[0][1] * a[1][0]
    t = (b[0] * a[1][1] - a[0][1] * b[1]) / det
    return (round(tip[0] + t * v[0], 4), round(tip[1] + t * v[1], 4))


LAMPS = [
    # ref, label, x, y, rot, pad1 (+), pad2
    ('LA1', 'OIL', 87.0, 127.0, 0, 'IGN+', 'OIL_SW'),
    ('LA2', 'CHARGE', 100.0, 120.0, 0, 'IGN+', 'CHARGE_LAMP'),
    ('LA3', 'ILL', 103.0, 156.0, 315, 'ILL', 'GND'),
    ('LA4', 'TURN_R', 181.0, 103.8, 135, 'TURN_R', 'GND'),
    ('LA5', 'BEAM', 200.0, 102.5, 135, 'HI_BEAM', 'GND'),
    ('LA6', 'TURN_L', 219.0, 104.0, 135, 'TURN_L', 'GND'),
    ('LA7', 'ILL', 183.0, 133.0, 225, 'ILL', 'GND'),
    ('LA8', 'ILL', 220.0, 122.0, 225, 'ILL', 'GND'),
    ('LA9', 'ILL', 224.0, 182.0, 45, 'ILL', 'GND'),
    ('LA10', 'ILL', 297.0, 156.0, 225, 'ILL', 'GND'),
    ('LA11', 'BRAKE', 299.7, 120.0, 0, 'IGN+', 'BRAKE_SW'),
    ('LA12', 'DOOR', 313.0, 127.0, 0, 'DOOR_1', 'DOOR_2'),
    ('LA13', 'CHECK_ENG', 325.5, 136.0, 0, 'IGN+', 'CHECK_ENG'),
]

# "+" mark: angle round the lamp, 90 = middle of pad 1; moved to clear other text
PLUS_R = 7.8
PLUS_DEG = {'LA1': 54, 'LA2': 54, 'LA11': 126}


def plus_xy(ref=None):
    a = math.radians(PLUS_DEG.get(ref, 90))
    return round(PLUS_R * math.cos(a), 4), round(-PLUS_R * math.sin(a), 4)


CONN_A = {1: 'TURN_R', 2: 'HI_BEAM', 3: 'TURN_L', 4: 'ILL', 7: 'IGN+', 8: 'COIL_NEG',
          10: 'OIL_SW', 12: 'FUEL_SENDER', 14: 'GAUGE_GND', 16: 'ALT_L'}
CONN_A_LABELS = {15: 'FOG'}
CONN_B = {1: 'TEMP_SENDER', 2: 'BRAKE_SW', 3: 'DOOR_1', 4: 'DOOR_2',
          6: 'SPEED_1', 7: 'SPEED_2', 8: 'CHECK_ENG', 10: 'GND'}

# nets without a global label or power symbol keep the root sheet prefix
LOCAL_NETS = {'CHARGE_LAMP'}
POWER_NETS = {'IGN+', 'GND'}


def net_name(net):
    return '/' + net if net in LOCAL_NETS else net


MOUNT_HOLES = [(54, 144), (75, 155), (106, 187), (110, 108), (155, 187),
               (165, 98), (234, 187), (235, 98), (290, 108), (294, 187),
               (325, 155), (346, 144)]
MOUNT_POST_D = 4.0        # housing posts through H1-H12
MOUNT_FP = f'MountingHole_Post{MOUNT_POST_D:.1f}mm_Petal6'


def components():
    """(ref, symbol, footprint, value, x, y, rot, {pin: net})."""
    c = []
    c.append(('J1', 'Conn_FPC_A', 'EdgeConn_FPC_16P_P3.0mm_A', 'Connector A',
              143.0, 110.75, 0, CONN_A))
    bx, by = conn_b_origin()
    c.append(('J2', 'Conn_FPC_B', 'EdgeConn_FPC_10P_P3.0mm_B', 'Connector B',
              bx, by, -B_ANGLE, CONN_B))
    for ref, label, x, y, rot, p1, p2 in LAMPS:
        c.append((ref, 'Lamp', 'BulbMount_B8.5D_Twist', label, x, y, rot,
                  {1: p1, 2: p2}))
    c.append(('J3', 'Terminal_Gauge', 'Terminal_Gauge_3x_D3.0mm_P10.0mm',
              'Fuel gauge', 75.0, 189.0, 0,
              {1: 'IGN+', 2: 'GAUGE_GND', 3: 'FUEL_SENDER'}))
    c.append(('J4', 'Terminal_Gauge', 'Terminal_Gauge_3x_D3.0mm_P10.0mm',
              'Temp gauge', 325.0, 189.0, 0,
              {1: 'IGN+', 2: 'GAUGE_GND', 3: 'TEMP_SENDER'}))
    c.append(('J5', 'Terminal_Tach', 'Terminal_Tach_3x_D4.5mm', 'Tachometer',
              131.0, 135.0, 0, {1: 'GND', 2: 'COIL_NEG', 3: 'IGN+'}))
    c.append(('J6', 'Terminal_Speed', 'Terminal_Speed_2x_D3.0mm_P17.0mm',
              'Speedometer', 273.4, 174.1, 39.0,
              {1: 'SPEED_1', 2: 'SPEED_2'}))
    c.append(('D1', 'D_Axial', 'D_DO-41_P15.24mm_Horizontal', '1N4007',
              116.0, 130.0, 180, {1: 'ALT_L', 2: 'CHARGE_LAMP'}))
    for i, (x, y) in enumerate(MOUNT_HOLES, 1):
        c.append((f'H{i}', 'MountingHole', MOUNT_FP,
                  'MountingHole', float(x), float(y), 0, {}))
    return c
