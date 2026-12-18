"""
WPO_Miter  -  Geometry Nodes (Blender 5.x)

Ghép 2 module (trái / phải) tại một góc bằng SHEAR theo gradient, không cắt, không ép:
  - Module trái : GIỮ NGUYÊN vị trí. Điểm nối = max theo trục chạy. f = 0 ở min -> 1 ở max.
  - Module phải : dời điểm nối (min theo trục chạy) về điểm nối của module trái, xoay quanh điểm đó.
                  f = 1 ở min -> 0 ở max.
  - Mỗi vertex dời dọc trục chạy một lượng  f · v · tan(θ/2)  (v = khoảng lệch ngang bên trái chiều đi;
    trái: dời lùi, phải: dời tới), nên mặt đầu của hai module cùng nằm trên mặt phẳng phân giác.

Input
-----
Module Left   object module trái
Module Right  object module phải
Angle         góc GIỮA hai module. 180° = thẳng hàng.  < 180° rẽ trái (ngược chiều kim đồng hồ nhìn từ +Z),
              > 180° rẽ phải.  Ví dụ rẽ 45°: Angle = 135° (trái) hoặc 225° (phải)
Along Y       Bật (mặc định): module chạy dọc trục Y, điểm nối = y max (trái) / y min (phải).
              Tắt: chạy dọc trục X, điểm nối = x max (trái) / x min (phải)

Quy ước
-------
- Chỉ dùng GEOMETRY của hai module, transform của object module không được dùng.
- Điểm nối nằm ở khoảng lệch ngang = 0 (Along Y: x = 0, Along X: y = 0) trong toạ độ local của từng module.
- Object mang modifier chỉ là host: geometry của nó bị bỏ, kết quả = module trái (đứng yên) + module phải.
- Module cần có edge loop dọc theo trục chạy để shear mượt.

Cách dùng: chọn 1 mesh bất kỳ làm host, đặt LEFT_OBJ / RIGHT_OBJ (hoặc gán trong modifier), Run Script.
DEMO = True để tự tạo 2 hộp (chạy dọc Y) + host để thử.
"""

import bpy
import math

GROUP_NAME = "WPO_Miter"
LEFT_OBJ = ""
RIGHT_OBJ = ""
DEMO = False

STAGES = [
    ("angle", "1 · GÓC & TRỤC  -  θ = 180° − Angle, tan(θ/2), chọn trục chạy",              (0.20, 0.32, 0.50)),
    ("left",  "2 · MODULE TRÁI  -  đứng yên, shear gradient (f: 0 ở đầu xa -> 1 ở điểm nối)", (0.25, 0.45, 0.30)),
    ("right", "3 · MODULE PHẢI  -  dời điểm nối về điểm nối của trái, shear (f: 1 ở điểm nối -> 0 ở đầu xa), xoay θ",
     (0.50, 0.32, 0.18)),
    ("out",   "4 · GỘP & XUẤT",                                                              (0.30, 0.30, 0.30)),
]


# --------------------------------------------------------------------------
def build_group():
    old = bpy.data.node_groups.get(GROUP_NAME)
    if old:
        bpy.data.node_groups.remove(old)

    ng = bpy.data.node_groups.new(GROUP_NAME, "GeometryNodeTree")
    nodes, links = ng.nodes, ng.links
    iface = ng.interface

    iface.new_socket("Geometry", in_out='OUTPUT', socket_type='NodeSocketGeometry')
    iface.new_socket("Geometry", in_out='INPUT', socket_type='NodeSocketGeometry')
    s = iface.new_socket("Module Left", in_out='INPUT', socket_type='NodeSocketObject')
    s.description = "Module trái (đứng yên). Điểm nối = max theo trục chạy"
    s = iface.new_socket("Module Right", in_out='INPUT', socket_type='NodeSocketObject')
    s.description = "Module phải (xoay quanh điểm nối). Điểm nối = min theo trục chạy"
    s = iface.new_socket("Angle", in_out='INPUT', socket_type='NodeSocketFloat')
    s.subtype = 'ANGLE'
    s.default_value = math.pi
    s.min_value = math.radians(1.0)
    s.max_value = math.radians(359.0)
    s.description = "Góc giữa hai module. 180° = thẳng hàng. <180° rẽ trái, >180° rẽ phải (vd rẽ 45°: 135° hoặc 225°)"
    s = iface.new_socket("Along Y", in_out='INPUT', socket_type='NodeSocketBool')
    s.default_value = True
    s.description = "Bật: module chạy dọc Y (điểm nối = y max / y min). Tắt: chạy dọc X (x max / x min)"

    # ---- helpers ---------------------------------------------------------
    owner = {}
    state = {"stage": None}

    def stage(key):
        state["stage"] = key

    def N(idname, label=None, **props):
        n = nodes.new(idname)
        owner[n.name] = state["stage"]
        if label:
            n.label = label
        for k, v in props.items():
            setattr(n, k, v)
        return n

    def pick(sockets, name):
        cands = [x for x in sockets if x.name == name]
        for x in cands:
            if x.enabled:
                return x
        return cands[0]

    def inp(node, name):
        return pick(node.inputs, name)

    def out(node, name):
        return pick(node.outputs, name)

    def put(sock, v):
        if isinstance(v, bpy.types.NodeSocket):
            links.new(v, sock)
        elif v is not None:
            sock.default_value = v

    def M(op, a, b=None, label=None):
        n = N("ShaderNodeMath", label, operation=op)
        put(n.inputs[0], a)
        if b is not None:
            put(n.inputs[1], b)
        return n.outputs[0]

    def SW(kind, cond, f, t, label=None):
        n = N("GeometryNodeSwitch", label, input_type=kind)
        put(inp(n, "Switch"), cond)
        put(inp(n, "False"), f)
        put(inp(n, "True"), t)
        return out(n, "Output")

    def along_vec(value, label):
        """Vector có `value` nằm trên trục chạy (X hoặc Y tuỳ switch), các thành phần khác = 0."""
        c = N("ShaderNodeCombineXYZ", label)
        put(c.inputs["X"], M('MULTIPLY', value, not_y, label="× (không phải Y)"))
        put(c.inputs["Y"], M('MULTIPLY', value, is_y, label="× (là Y)"))
        return c.outputs[0]

    stage("io")
    gi = N("NodeGroupInput")
    go = N("NodeGroupOutput")

    # ======================================================================
    # 1. GÓC & TRỤC
    # ======================================================================
    stage("angle")
    theta = M('SUBTRACT', math.pi, gi.outputs["Angle"], label="θ = 180° − Angle")
    tan_half = M('TANGENT', M('MULTIPLY', theta, 0.5, label="θ / 2"), label="tan(θ/2)")
    is_y = M('MULTIPLY', gi.outputs["Along Y"], 1.0, label="Trục chạy là Y? (1/0)")
    not_y = M('SUBTRACT', 1.0, is_y, label="Trục chạy là X? (1/0)")

    # ======================================================================
    # 2 / 3. MODULE
    # ======================================================================
    def module(key, obj_socket, is_left):
        stage(key)
        info = N("GeometryNodeObjectInfo", "Module trái" if is_left else "Module phải",
                 transform_space='ORIGINAL')
        put(info.inputs["Object"], obj_socket)
        geo = out(info, "Geometry")

        bb = N("GeometryNodeBoundBox", "Hộp bao")
        put(inp(bb, "Geometry"), geo)
        smin = N("ShaderNodeSeparateXYZ", "Min")
        put(smin.inputs[0], out(bb, "Min"))
        smax = N("ShaderNodeSeparateXYZ", "Max")
        put(smax.inputs[0], out(bb, "Max"))
        u_min = SW('FLOAT', gi.outputs["Along Y"], smin.outputs["X"], smin.outputs["Y"], "Min theo trục chạy")
        u_max = SW('FLOAT', gi.outputs["Along Y"], smax.outputs["X"], smax.outputs["Y"], "Max theo trục chạy")
        length = M('MAXIMUM', M('SUBTRACT', u_max, u_min, label="max − min"), 0.0001, label="Chiều dài module (L)")

        if is_left:
            work = geo                                           # module trái đứng yên
        else:
            tr0 = N("GeometryNodeTransform", "Dời điểm nối về gốc")
            put(inp(tr0, "Geometry"), geo)
            put(inp(tr0, "Translation"), along_vec(M('MULTIPLY', u_min, -1.0, label="−min"), "−(điểm nối)"))
            work = out(tr0, "Geometry")

        pos = N("GeometryNodeInputPosition").outputs[0]
        sp = N("ShaderNodeSeparateXYZ", "x, y, z của vertex")
        put(sp.inputs[0], pos)
        u = SW('FLOAT', gi.outputs["Along Y"], sp.outputs["X"], sp.outputs["Y"], "u: toạ độ dọc trục chạy")
        v = SW('FLOAT', gi.outputs["Along Y"], sp.outputs["Y"],
               M('MULTIPLY', sp.outputs["X"], -1.0, label="−x"), "v: lệch ngang bên trái chiều đi")

        if is_left:
            ratio = M('DIVIDE', M('SUBTRACT', u, u_max, label="u − u max"), length, label="(u − u max) / L")
            f_raw = M('ADD', 1.0, ratio, label="1 + (u − u max)/L")
        else:
            ratio = M('DIVIDE', u, length, label="u / L")
            f_raw = M('SUBTRACT', 1.0, ratio, label="1 − u/L")
        f = M('MAXIMUM', M('MINIMUM', f_raw, 1.0, label="≤ 1"), 0.0, label="Gradient f (tuyến tính 0 -> 1)")
        du = M('MULTIPLY', M('MULTIPLY', f, v, label="f · v"), tan_half, label="f · v · tan(θ/2)")
        if is_left:
            du = M('MULTIPLY', du, -1.0, label="Trái: dời lùi")

        sh = N("GeometryNodeSetPosition", "SHEAR theo gradient")
        put(inp(sh, "Geometry"), work)
        put(inp(sh, "Offset"), along_vec(du, "Offset dọc trục chạy"))
        return out(sh, "Geometry"), u_max

    left_geo, left_joint_u = module("left", gi.outputs["Module Left"], True)
    right_geo, _ = module("right", gi.outputs["Module Right"], False)

    stage("right")
    eul = N("ShaderNodeCombineXYZ", "Euler (0, 0, θ)")
    put(eul.inputs["Z"], theta)
    e2r = N("FunctionNodeEulerToRotation", "Góc xoay")
    put(inp(e2r, "Euler"), eul.outputs[0])
    rot = N("GeometryNodeTransform", "Xoay θ quanh Z rồi đặt vào điểm nối của module trái")
    put(inp(rot, "Geometry"), right_geo)
    put(inp(rot, "Rotation"), out(e2r, "Rotation"))
    put(inp(rot, "Translation"), along_vec(left_joint_u, "Điểm nối của module trái"))
    right_final = out(rot, "Geometry")

    # ======================================================================
    # 4. GỘP
    # ======================================================================
    stage("out")
    jn = N("GeometryNodeJoinGeometry", "Gộp hai module")
    links.new(left_geo, inp(jn, "Geometry"))
    links.new(right_final, inp(jn, "Geometry"))
    links.new(out(jn, "Geometry"), go.inputs["Geometry"])

    layout(ng, owner)
    return ng


# --------------------------------------------------------------------------
def layout(ng, owner):
    COL_W, GAP_Y, STAGE_GAP, TOP = 270, 28, 140, 90
    nodes, links = ng.nodes, ng.links

    preds = {n.name: [] for n in nodes}
    for lk in links:
        preds[lk.to_node.name].append(lk.from_node.name)

    depth = {}

    def get_depth(name):
        if name in depth:
            return depth[name]
        depth[name] = 0
        d = 0
        for p in preds[name]:
            if owner.get(p) == owner.get(name):
                d = max(d, get_depth(p) + 1)
        depth[name] = d
        return d

    def est_h(n):
        rows = sum(1 for x in n.outputs if x.enabled and not x.hide)
        for x in n.inputs:
            if x.enabled and not x.hide:
                rows += 4 if (x.type == 'VECTOR' and not x.is_linked and not x.hide_value) else 1
        return 46 + 22 * rows

    x_cursor = 0
    ypos = {}
    for key, title, color in STAGES:
        members = [n for n in nodes if owner.get(n.name) == key]
        if not members:
            continue
        for n in members:
            get_depth(n.name)
        maxd = max(depth[n.name] for n in members)

        cols = {}
        for n in members:
            cols.setdefault(depth[n.name], []).append(n)

        def restack():
            for lst in cols.values():
                cur_y = 0
                for n in lst:
                    ypos[n.name] = cur_y
                    cur_y += est_h(n) + GAP_Y

        restack()
        for _ in range(3):
            for lst in cols.values():
                def bary(n):
                    ys = [ypos[p] for p in preds[n.name] if owner.get(p) == key and p in ypos]
                    return sum(ys) / len(ys) if ys else ypos[n.name]
                lst.sort(key=bary)
            restack()

        for n in members:
            n.location = (x_cursor + depth[n.name] * COL_W, -(TOP + ypos[n.name]))

        fr = nodes.new("NodeFrame")
        fr.label = title
        fr.label_size = 22
        fr.use_custom_color = True
        fr.color = color
        fr.shrink = True
        for n in members:
            n.parent = fr

        x_cursor += (maxd + 1) * COL_W + STAGE_GAP

    for n in nodes:
        if owner.get(n.name) == "io":
            if n.bl_idname == "NodeGroupInput":
                n.location = (-COL_W - 80, -TOP)
            else:
                n.location = (x_cursor, -TOP)


# --------------------------------------------------------------------------
def add_modifier(obj, ng, left=None, right=None):
    wanted = {"Module Left": left, "Module Right": right}

    # 1) gán mặc định ngay trên interface để modifier mới tạo nhận luôn (không phụ thuộc id property)
    for item in ng.interface.items_tree:
        if item.item_type == 'SOCKET' and item.in_out == 'INPUT' and wanted.get(item.name) is not None:
            try:
                item.default_value = wanted[item.name]
            except Exception as exc:
                print(f"[INFO] Không đặt được mặc định cho '{item.name}':", exc)

    mod = obj.modifiers.new("WPO Miter", 'NODES')
    mod.node_group = ng

    # 2) cách thứ hai: gán thẳng vào modifier (bản Blender này có thể không cho phép -> bỏ qua)
    for item in ng.interface.items_tree:
        if item.item_type == 'SOCKET' and item.in_out == 'INPUT' and wanted.get(item.name) is not None:
            try:
                mod[item.identifier] = wanted[item.name]
            except Exception as exc:
                print(f"[INFO] Không gán trực tiếp được '{item.name}' vào modifier ({exc}). "
                      f"Nếu ô còn trống, chọn tay trong panel modifier.")
    return mod


def make_demo():
    import bmesh

    def box(name, y_shift, loc_x):
        me = bpy.data.meshes.new(name)
        bm = bmesh.new()
        bmesh.ops.create_cube(bm, size=2.0)
        for v in bm.verts:
            v.co.y += y_shift
            v.co.x *= 0.3
            v.co.z = (v.co.z + 1.0) * 0.2
        long_edges = [e for e in bm.edges if abs(e.verts[0].co.y - e.verts[1].co.y) > 0.5]
        bmesh.ops.subdivide_edges(bm, edges=long_edges, cuts=7, use_grid_fill=True)
        bm.to_mesh(me)
        bm.free()
        ob = bpy.data.objects.new(name, me)
        bpy.context.collection.objects.link(ob)
        ob.location = (loc_x, 0, 0)          # chỉ để dễ nhìn, transform không được dùng
        return ob

    left = box("WPO_Left", -1.0, -3.0)       # y: -2 .. 0
    right = box("WPO_Right", 1.0, 3.0)       # y:  0 .. 2
    me = bpy.data.meshes.new("WPO_Host")
    me.from_pydata([(0, 0, 0)], [], [])
    host = bpy.data.objects.new("WPO_Host", me)
    bpy.context.collection.objects.link(host)
    return host, left, right


# --------------------------------------------------------------------------
ng = build_group()
print(f"[OK] Đã tạo node group '{ng.name}'")

host = bpy.context.active_object
left = bpy.data.objects.get(LEFT_OBJ) if LEFT_OBJ else None
right = bpy.data.objects.get(RIGHT_OBJ) if RIGHT_OBJ else None

if DEMO:
    host, left, right = make_demo()

if host is not None and host.type == 'MESH':
    add_modifier(host, ng, left, right)
    print(f"[OK] Đã thêm modifier vào '{host.name}'")
else:
    print("Chưa có mesh host nào được chọn: chọn 1 mesh bất kỳ rồi chạy lại, "
          "hoặc thêm modifier Geometry Nodes thủ công.")
