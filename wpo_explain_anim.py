"""
WPO Explain Animation  (Blender 5.2)

Cách dùng
  1. Bật addon WPO Connect và chọn WPO_A trong panel WPO.
  2. Chọn B, rồi chọn C sao cho C là active (giống lúc Run addon).
  3. Mở Text Editor, dán script này, bấm Run Script.
  4. Script tự tạo WPO thật, dựng animation 6s (24 fps), camera và Eevee.
     Render: Render > Render Animation.

Chạy lại script sẽ xoá bản dựng cũ (collection "WPO_Explain", gồm cả WPO đã tạo).
"""
import math

import bpy
import bmesh
from mathutils import Matrix, Vector

# ------------------------------------------------------------------ cấu hình
CHOICE = 'NORMAL'            # 'NORMAL' (góc thường) hoặc 'OPPOSITE' (góc đối)
FPS = 24
END_FRAME = 144
RES = (1920, 1080)

# mốc thời gian (frame)
T_LINES = (12, 42)           # hai đường sáng mọc ra theo trục Y
T_DOT = (42, 60)             # điểm giao + sóng vòng
T_ARROWS = (60, 90)          # mũi tên chạy từ B, C về điểm giao
T_ARC = (86, 108)            # vòng cung đo góc + số
T_GHOST = 104                # khung dây của WPO hiện
T_SOLID = 122                # WPO đặc hiện, khung dây tắt
T_FADE = (126, 138)          # các lớp phủ thu nhỏ biến mất

COL_LINE = (0.1, 0.85, 1.0)
COL_DOT = (1.0, 0.85, 0.05)
COL_ARC = (1.0, 0.45, 0.05)
COL_TEXT = (1.0, 1.0, 1.0)
GLOW = 6.0

COLL_NAME = "WPO_Explain"


# ------------------------------------------------------------------ hình học
def cross2(a, b):
    return a.x * b.y - a.y * b.x


def world_corners(obj):
    """8 góc bounding box trong world; collection instance lấy theo object con."""
    if obj.instance_type == 'COLLECTION' and obj.instance_collection:
        coll = obj.instance_collection
        base = obj.matrix_world @ Matrix.Translation(-coll.instance_offset)
        pts = []
        for child in coll.all_objects:
            if child.type in {'MESH', 'CURVE', 'SURFACE', 'FONT', 'META'}:
                m = base @ child.matrix_world
                pts += [m @ Vector(c) for c in child.bound_box]
        if pts:
            return pts
    if obj.type in {'MESH', 'CURVE', 'SURFACE', 'FONT', 'META'}:
        return [obj.matrix_world @ Vector(c) for c in obj.bound_box]
    return [obj.matrix_world.translation.copy()]


def line_of(obj):
    m = obj.matrix_world
    origin = m.translation.to_2d()
    direction = m.to_3x3().col[1].to_2d()
    if direction.length < 1e-4:
        raise RuntimeError(f"Trục Y của '{obj.name}' thẳng đứng")
    return origin, direction.normalized()


def solve(b, c):
    pb, db = line_of(b)
    pc, dc = line_of(c)
    den = cross2(db, dc)
    if abs(den) < 1e-3:
        raise RuntimeError("Trục Y của B và C song song")
    point = pb + db * (cross2(pc - pb, dc) / den)

    def toward(origin, d):
        side = (origin - point).dot(d)
        if abs(side) < 1e-4:
            raise RuntimeError("Origin trùng giao điểm")
        return d.copy() if side > 0 else -d

    arm_b = toward(pb, db)
    arm_c = toward(pc, dc)
    return point, pb, db, pc, dc, arm_b, arm_c


# ------------------------------------------------------------------ vật liệu
def emission_material(name, color):
    mat = bpy.data.materials.new(name)
    mat.use_nodes = True
    nt = mat.node_tree
    nt.nodes.clear()
    out = nt.nodes.new("ShaderNodeOutputMaterial")
    em = nt.nodes.new("ShaderNodeEmission")
    em.inputs["Color"].default_value = (*color, 1.0)
    em.inputs["Strength"].default_value = GLOW
    nt.links.new(em.outputs[0], out.inputs[0])
    return mat


def ghost_material_group(mat):
    """Node group nhỏ: gán 1 material cho toàn bộ geometry."""
    ng = bpy.data.node_groups.new("WPO_Ghost_Material", 'GeometryNodeTree')
    ng.interface.new_socket("Geometry", in_out='INPUT', socket_type='NodeSocketGeometry')
    ng.interface.new_socket("Geometry", in_out='OUTPUT', socket_type='NodeSocketGeometry')
    gin = ng.nodes.new("NodeGroupInput")
    gout = ng.nodes.new("NodeGroupOutput")
    setm = ng.nodes.new("GeometryNodeSetMaterial")
    setm.inputs["Material"].default_value = mat
    ng.links.new(gin.outputs[0], setm.inputs["Geometry"])
    ng.links.new(setm.outputs[0], gout.inputs[0])
    return ng


# ------------------------------------------------------------------ keyframe
def key(obj, path, frame, value, index=-1):
    setattr_path(obj, path, value, index)
    obj.keyframe_insert(data_path=path, index=index, frame=frame)


def setattr_path(obj, path, value, index):
    if index == -1:
        setattr(obj, path, value)
    else:
        getattr(obj, path)[index] = value


def key_scale(obj, frame, value):
    obj.scale = value
    obj.keyframe_insert(data_path="scale", frame=frame)


def hide_until(obj, frame_show, frame_hide=None):
    """Ẩn trước frame_show, hiện từ frame_show, ẩn lại từ frame_hide."""
    for prop in ("hide_render", "hide_viewport"):
        setattr(obj, prop, True)
        obj.keyframe_insert(data_path=prop, frame=1)
        setattr(obj, prop, False)
        obj.keyframe_insert(data_path=prop, frame=frame_show)
        if frame_hide is not None:
            setattr(obj, prop, True)
            obj.keyframe_insert(data_path=prop, frame=frame_hide)


# ------------------------------------------------------------------ dựng mesh
def new_obj(name, mesh, coll, mats=()):
    obj = bpy.data.objects.new(name, mesh)
    for m in mats:
        mesh.materials.append(m)
    coll.objects.link(obj)
    return obj


def bar_mesh(w):
    """Hộp mỏng chạy từ y = 0 đến y = 1."""
    me = bpy.data.meshes.new("bar")
    bm = bmesh.new()
    bmesh.ops.create_cube(bm, size=1.0)
    for v in bm.verts:
        v.co = Vector((v.co.x * 2 * w, v.co.y + 0.5, v.co.z * 2 * w))
    bm.to_mesh(me)
    bm.free()
    return me


def arrow_mesh(size):
    """Mũi tên (nón) hướng +Y, đáy tại gốc."""
    me = bpy.data.meshes.new("arrow")
    bm = bmesh.new()
    bmesh.ops.create_cone(
        bm, cap_ends=True, segments=20, radius1=size * 0.45, radius2=0.0, depth=size,
        matrix=Matrix.Rotation(-math.pi / 2, 4, 'X') @ Matrix.Translation((0, 0, size / 2)))
    bm.to_mesh(me)
    bm.free()
    return me


def arc_mesh(a0, sweep, radius, width, steps=48):
    me = bpy.data.meshes.new("arc")
    bm = bmesh.new()
    rings = []
    for i in range(steps + 1):
        a = a0 + sweep * i / steps
        d = Vector((math.cos(a), math.sin(a), 0))
        rings.append((bm.verts.new(d * (radius - width)), bm.verts.new(d * (radius + width))))
    for i in range(steps):
        bm.faces.new((rings[i][0], rings[i][1], rings[i + 1][1], rings[i + 1][0]))
    bm.to_mesh(me)
    bm.free()
    return me


def text_obj(name, body, size, mat, coll):
    cu = bpy.data.curves.new(name, 'FONT')
    cu.body = body
    cu.size = size
    cu.align_x = 'CENTER'
    cu.align_y = 'CENTER'
    cu.materials.append(mat)
    obj = bpy.data.objects.new(name, cu)
    coll.objects.link(obj)
    return obj


# ------------------------------------------------------------------ chính
def main():
    context = bpy.context
    scene = context.scene

    # dọn bản dựng cũ
    old = bpy.data.collections.get(COLL_NAME)
    if old:
        for o in list(old.all_objects):
            bpy.data.objects.remove(o)
        bpy.data.collections.remove(old)

    c = context.active_object
    sel = context.selected_objects
    if c is None or len(sel) != 2 or c not in sel:
        raise RuntimeError("Chọn đúng 2 object (hoặc collection instance), C là active")
    b = next(o for o in sel if o != c)

    point, pb, db, pc, dc, arm_b, arm_c = solve(b, c)

    # ---- WPO thật từ addon (dùng đúng logic addon) --------------------------
    if not hasattr(bpy.ops, "wpo") or not hasattr(bpy.ops.wpo, "connect"):
        raise RuntimeError("Chưa bật addon WPO Connect")
    if scene.wpo_template is None:
        raise RuntimeError("Chưa chọn WPO_A trong panel WPO")
    bpy.ops.wpo.connect('EXEC_DEFAULT', choice=CHOICE)
    wpo = context.active_object
    wpo.name = "WPO_Result"

    coll = bpy.data.collections.new(COLL_NAME)
    scene.collection.children.link(coll)
    for cc in list(wpo.users_collection):
        cc.objects.unlink(wpo)
    coll.objects.link(wpo)

    context.view_layer.update()
    mod = next(m for m in wpo.modifiers if m.type == 'NODES')
    angle_ident = next(i.identifier for i in mod.node_group.interface.items_tree
                       if i.item_type == 'SOCKET' and i.in_out == 'INPUT' and i.name == "Angle")
    angle_deg = math.degrees(getattr(mod.properties.inputs, angle_ident).value)

    # ---- kích thước cảnh ----------------------------------------------------
    pts = world_corners(b) + world_corners(c) + world_corners(wpo)
    lo = Vector((min(p.x for p in pts), min(p.y for p in pts), min(p.z for p in pts)))
    hi = Vector((max(p.x for p in pts), max(p.y for p in pts), max(p.z for p in pts)))
    center = (lo + hi) / 2
    R = max((hi - lo).length / 2, 0.5)
    lift = hi.z + 0.015 * R
    margin = 0.12 * R
    w = max(0.006 * R, 0.004)

    P = Vector((point.x, point.y, lift))

    # ---- vật liệu -----------------------------------------------------------
    m_line = emission_material("WPO_Line", COL_LINE)
    m_dot = emission_material("WPO_Dot", COL_DOT)
    m_arc = emission_material("WPO_Arc", COL_ARC)
    m_text = emission_material("WPO_Text", COL_TEXT)

    overlays = []     # object cần thu nhỏ ở cuối

    # ---- 1. hai đường sáng theo trục Y local ---------------------------------
    for name, obj, origin, d in (("B", b, pb, db), ("C", c, pc, dc)):
        ts = [(Vector((p.x, p.y)) - origin).dot(d) for p in world_corners(obj)]
        t_p = (point - origin).dot(d)
        t_hi = max(max(ts), t_p) + margin
        t_lo = min(min(ts), t_p) - margin
        for tag, length, direction in (("+", t_hi, d), ("-", -t_lo, -d)):
            if length <= 1e-3:
                continue
            bar = new_obj(f"Line_{name}{tag}", bar_mesh(w), coll, [m_line])
            bar.location = Vector((origin.x, origin.y, lift))
            bar.rotation_euler.z = math.atan2(direction.y, direction.x) - math.pi / 2
            key_scale(bar, 1, (1, 0.0001, 1))
            key_scale(bar, T_LINES[0], (1, 0.0001, 1))
            key_scale(bar, T_LINES[1], (1, length, 1))
            key_scale(bar, T_FADE[0], (1, length, 1))
            key_scale(bar, T_FADE[1], (0, length, 0))
            overlays.append(bar)

    # ---- 2. điểm giao + sóng vòng -------------------------------------------
    dot_r = 0.022 * R
    bpy.ops.mesh.primitive_uv_sphere_add(radius=dot_r, segments=24, ring_count=12, location=P)
    dot = context.active_object
    dot.name = "Dot"
    for cc in list(dot.users_collection):
        cc.objects.unlink(dot)
    coll.objects.link(dot)
    dot.data.materials.append(m_dot)
    key_scale(dot, 1, (0, 0, 0))
    key_scale(dot, T_DOT[0], (0, 0, 0))
    key_scale(dot, T_DOT[0] + 6, (1.6, 1.6, 1.6))
    key_scale(dot, T_DOT[1], (1, 1, 1))
    key_scale(dot, T_FADE[0], (1, 1, 1))
    key_scale(dot, T_FADE[1], (0, 0, 0))
    overlays.append(dot)

    bpy.ops.mesh.primitive_torus_add(major_radius=1.0, minor_radius=0.025, major_segments=64,
                                     minor_segments=8, location=P)
    ring = context.active_object
    ring.name = "Ripple"
    for cc in list(ring.users_collection):
        cc.objects.unlink(ring)
    coll.objects.link(ring)
    ring.data.materials.append(m_dot)
    key_scale(ring, 1, (0, 0, 0))
    key_scale(ring, T_DOT[0] + 2, (0.0001, 0.0001, 0.0001))
    key_scale(ring, T_DOT[1], (0.12 * R, 0.12 * R, 0.12 * R))
    key_scale(ring, T_DOT[1] + 1, (0, 0, 0))
    overlays.append(ring)

    # ---- 3. mũi tên đi từ B, C về điểm giao ---------------------------------
    asize = 0.05 * R
    for name, origin in (("B", pb), ("C", pc)):
        start = Vector((origin.x, origin.y, lift))     # mũi tên chạy từ object về giao điểm
        end = P
        arrow = new_obj(f"Arrow_{name}", arrow_mesh(asize), coll, [m_line])
        direction = (point - origin).normalized()
        arrow.rotation_euler.z = math.atan2(direction.y, direction.x) - math.pi / 2
        arrow.location = start
        key_scale(arrow, 1, (0, 0, 0))
        key_scale(arrow, T_ARROWS[0], (0, 0, 0))
        key_scale(arrow, T_ARROWS[0] + 4, (1, 1, 1))
        key_scale(arrow, T_ARROWS[1] - 2, (1, 1, 1))
        key_scale(arrow, T_ARROWS[1], (0, 0, 0))
        arrow.location = start
        arrow.keyframe_insert("location", frame=T_ARROWS[0])
        arrow.location = Vector((end.x, end.y, lift)) - Vector((direction.x, direction.y, 0)) * asize
        arrow.keyframe_insert("location", frame=T_ARROWS[1] - 2)
        arrow.location = Vector((end.x, end.y, lift))
        arrow.keyframe_insert("location", frame=T_ARROWS[1])
        overlays.append(arrow)

    # ---- 4. vòng cung đo góc + số -------------------------------------------
    inner = arm_b.angle(arm_c)
    sweep_sign = 1.0 if cross2(arm_b, arm_c) > 0 else -1.0
    a0 = math.atan2(arm_b.y, arm_b.x)
    dist_b = (point - pb).length
    dist_c = (point - pc).length
    arc_r = max(0.35 * min(dist_b, dist_c), 0.08 * R)
    arc = new_obj("Arc", arc_mesh(a0, sweep_sign * inner, arc_r, w * 1.4), coll, [m_arc])
    arc.location = P
    bm_mod = arc.modifiers.new("Build", 'BUILD')
    bm_mod.frame_start = T_ARC[0]
    bm_mod.frame_duration = T_ARC[1] - T_ARC[0]
    key_scale(arc, T_FADE[0], (1, 1, 1))
    key_scale(arc, T_FADE[1], (0, 0, 0))
    overlays.append(arc)

    bis = (arm_b + arm_c)
    bis = bis.normalized() if bis.length > 1e-4 else Vector((-arm_b.y, arm_b.x))
    label_pos = Vector((point.x, point.y, lift)) + Vector((bis.x, bis.y, 0)) * arc_r * 1.7
    shown = f"{round(math.degrees(inner), 1):g}°"
    label = text_obj("Angle_Label", shown, 0.07 * R, m_text, coll)
    label.location = label_pos
    key_scale(label, 1, (0, 0, 0))
    key_scale(label, T_ARC[0] + 6, (0, 0, 0))
    key_scale(label, T_ARC[1], (1, 1, 1))
    key_scale(label, T_FADE[0], (1, 1, 1))
    key_scale(label, T_FADE[1], (0, 0, 0))
    overlays.append(label)

    # nhãn B, C cạnh mỗi object
    for name, origin, arm in (("B", pb, arm_b), ("C", pc, arm_c)):
        perp = Vector((-arm.y, arm.x))
        pos = Vector((origin.x, origin.y, lift)) + Vector((perp.x, perp.y, 0)) * 0.08 * R
        t = text_obj(f"Label_{name}", name, 0.06 * R, m_text, coll)
        t.location = pos
        key_scale(t, 1, (0, 0, 0))
        key_scale(t, T_LINES[0], (0, 0, 0))
        key_scale(t, T_LINES[0] + 8, (1, 1, 1))
        key_scale(t, T_FADE[0], (1, 1, 1))
        key_scale(t, T_FADE[1], (0, 0, 0))
        overlays.append(t)

    # ---- 5. WPO: khung dây rồi đặc ------------------------------------------
    ghost = wpo.copy()
    ghost.name = "WPO_Ghost"
    ghost.data = wpo.data.copy()
    dec = ghost.modifiers.new("Planar", 'DECIMATE')      # gộp tam giác cùng mặt phẳng
    dec.decimate_type = 'DISSOLVE'
    dec.angle_limit = math.radians(2)
    dec.delimit = {'MATERIAL'}
    wf = ghost.modifiers.new("Wire", 'WIREFRAME')
    wf.thickness = w * 1.2
    wf.use_replace = True
    sm = ghost.modifiers.new("Glow", 'NODES')
    sm.node_group = ghost_material_group(m_line)
    coll.objects.link(ghost)
    hide_until(ghost, T_GHOST, T_SOLID)
    hide_until(wpo, T_SOLID)

    # ---- camera, ánh sáng, render -------------------------------------------
    cam_data = bpy.data.cameras.new("WPO_Explain_Cam")
    cam_data.lens = 40
    cam = bpy.data.objects.new("WPO_Explain_Cam", cam_data)
    coll.objects.link(cam)
    elev = math.radians(58)
    cam.location = center + Vector((0, -math.cos(elev), math.sin(elev))) * R * 4.2
    cam.rotation_euler = (center - cam.location).to_track_quat('-Z', 'Y').to_euler()
    scene.camera = cam

    if not any(o.type == 'LIGHT' for o in scene.objects):
        sun_data = bpy.data.lights.new("WPO_Explain_Sun", 'SUN')
        sun_data.energy = 3.0
        sun = bpy.data.objects.new("WPO_Explain_Sun", sun_data)
        sun.rotation_euler = (math.radians(50), 0, math.radians(30))
        coll.objects.link(sun)

    world = scene.world or bpy.data.worlds.new("World")
    scene.world = world
    world.use_nodes = True
    bg = world.node_tree.nodes.get("Background")
    if bg:
        bg.inputs[0].default_value = (0.035, 0.035, 0.04, 1)
        bg.inputs[1].default_value = 1.0

    scene.render.engine = 'BLENDER_EEVEE'
    scene.render.fps = FPS
    scene.render.resolution_x, scene.render.resolution_y = RES
    scene.render.resolution_percentage = 100
    scene.frame_start, scene.frame_end = 1, END_FRAME
    scene.frame_set(1)

    setup_glow(scene)

    print(f"[WPO Explain] P = {tuple(round(v, 3) for v in point)}  "
          f"góc kẹp = {math.degrees(inner):.1f}°  Angle input = {angle_deg:.1f}°")


def setup_glow(scene):
    """Glare (bloom) trong compositor; nếu API khác thì bỏ qua."""
    try:
        tree = bpy.data.node_groups.new("WPO_Explain_Glow", 'CompositorNodeTree')
        tree.interface.new_socket("Image", in_out='OUTPUT', socket_type='NodeSocketColor')
        rl = tree.nodes.new("CompositorNodeRLayers")
        glare = tree.nodes.new("CompositorNodeGlare")
        out = tree.nodes.new("NodeGroupOutput")
        glare.inputs["Type"].default_value = 'Bloom'
        glare.inputs["Threshold"].default_value = 1.0
        glare.inputs["Strength"].default_value = 0.6
        tree.links.new(rl.outputs["Image"], glare.inputs["Image"])
        tree.links.new(glare.outputs["Image"], out.inputs[0])
        scene.compositing_node_group = tree
    except Exception as exc:       # noqa: BLE001
        print("[WPO Explain] Bỏ qua glow:", exc)


main()
