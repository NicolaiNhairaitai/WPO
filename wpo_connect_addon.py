bl_info = {
    "name": "WPO Connect",
    "author": "WPO",
    "version": (1, 2, 0),
    "blender": (5, 2, 0),
    "location": "View3D > Sidebar (N) > WPO",
    "description": "Clone WPO host (WPO_Miter) để nối 2 object / collection instance B và C (C active)",
    "category": "Object",
}

import math

import bpy
from mathutils import Matrix, Vector

SOCKETS = ("Module Left", "Module Right", "Angle", "Along Y")
EPS = 1e-4


# ---------------------------------------------------------------- WPO host
def find_miter_modifier(obj):
    """Trả về (modifier, {tên socket: identifier}) của modifier WPO_Miter, hoặc (None, None)."""
    for mod in obj.modifiers:
        if mod.type != 'NODES' or not mod.node_group:
            continue
        ids = {
            item.name: item.identifier
            for item in mod.node_group.interface.items_tree
            if item.item_type == 'SOCKET' and item.in_out == 'INPUT'
        }
        if all(name in ids for name in SOCKETS):
            return mod, ids
    return None, None


def mod_input(mod, identifier):
    return getattr(mod.properties.inputs, identifier)


def joint_local(context, mod, ids):
    """Điểm nối trong local của host = max theo trục chạy của module trái."""
    left = mod_input(mod, ids["Module Left"]).value
    right = mod_input(mod, ids["Module Right"]).value
    if left is None or right is None:
        raise ValueError("WPO host chưa gán Module Left / Module Right")
    if left.type != 'MESH':
        raise ValueError("Module Left phải là mesh")

    along_y = bool(mod_input(mod, ids["Along Y"]).value)
    axis = 1 if along_y else 0
    evaluated = left.evaluated_get(context.evaluated_depsgraph_get())
    u_max = max(corner[axis] for corner in evaluated.bound_box)

    joint = Vector((0.0, 0.0, 0.0))
    joint[axis] = u_max
    return joint, along_y


# ---------------------------------------------------------------- hình học
def cross2(a, b):
    return a.x * b.y - a.y * b.x


def line_of(obj):
    """(gốc, hướng Y local) chiếu lên mặt phẳng XY."""
    m = obj.matrix_world
    origin = m.translation.to_2d()
    direction = m.to_3x3().col[1].to_2d()
    if direction.length < EPS:
        raise ValueError(f"Trục Y của '{obj.name}' đang thẳng đứng hoặc scale = 0")
    return origin, direction.normalized()


def arm_direction(obj, origin, direction, point):
    """Hướng từ giao điểm về phía object."""
    side = (origin - point).dot(direction)
    if abs(side) < EPS:
        raise ValueError(f"Origin của '{obj.name}' trùng giao điểm, không xác định được phía")
    return direction.copy() if side > 0 else -direction


def solve(context):
    """Tính giao điểm và hướng 2 nhánh. C = active, B = object còn lại."""
    c = context.active_object
    selected = context.selected_objects
    if len(selected) != 2 or c not in selected:
        raise ValueError("Chọn đúng 2 object (hoặc collection instance), C là active")
    b = next(o for o in selected if o != c)

    pb, db = line_of(b)
    pc, dc = line_of(c)
    den = cross2(db, dc)
    if abs(den) < 1e-3:
        raise ValueError("Trục Y của B và C song song, không có giao điểm")

    point = pb + db * (cross2(pc - pb, dc) / den)
    arm_b = arm_direction(b, pb, db, point)
    arm_c = arm_direction(c, pc, dc, point)

    return {
        "location": Vector((point.x, point.y, c.matrix_world.translation.z)),
        "arm_b": arm_b,
        "arm_c": arm_c,
        "angle": arm_b.angle(arm_c),     # góc kẹp giữa 2 nhánh
    }


def travel(data, choice):
    """(hướng vào, hướng ra) tại giao điểm.

    NORMAL   : Module Left về phía B, Module Right về phía C.
    OPPOSITE : đảo lại (Left về C, Right về B) -> Angle = 360° - góc thường,
               vẫn nối B với C nhưng gờ nằm ở phía ngược lại.
    """
    first, second = data["arm_b"], data["arm_c"]
    if choice == 'OPPOSITE':
        first, second = second, first
    return -first, second


# ---------------------------------------------------------------- operator
class WPO_OT_connect(bpy.types.Operator):
    bl_idname = "wpo.connect"
    bl_label = "Nối B → C bằng WPO"
    bl_options = {'REGISTER', 'UNDO'}

    choice: bpy.props.EnumProperty(
        name="Góc",
        items=[('NORMAL', "Góc thường", "Module Left về phía B, Right về phía C"),
               ('OPPOSITE', "Góc đối (360° − góc)", "Module Left về phía C, Right về phía B")],
        default='NORMAL',
    )

    @classmethod
    def poll(cls, context):
        return context.mode == 'OBJECT' and context.scene.wpo_template is not None

    # ---- tạo / đặt WPO ----------------------------------------------------
    def _create(self, context):
        """Tính toán và tạo clone. Trả về False nếu lỗi."""
        template = context.scene.wpo_template
        mod, ids = find_miter_modifier(template)
        if mod is None:
            self.report({'ERROR'}, f"'{template.name}' không có modifier WPO_Miter")
            return False
        try:
            self._data = solve(context)
            self._joint, self._along_y = joint_local(context, mod, ids)
        except ValueError as exc:
            self.report({'ERROR'}, str(exc))
            return False

        clone = template.copy()
        if template.data:
            clone.data = template.data.copy()
        clone.animation_data_clear()
        clone.constraints.clear()
        clone.parent = None
        context.collection.objects.link(clone)
        clone.hide_viewport = False
        clone.hide_render = False
        clone.hide_set(False)

        self._clone = clone
        self._scale = template.scale.copy()
        self._mod_name = mod.name
        self._angle_id = ids["Angle"]
        self._apply()
        return True

    def _apply(self):
        """Đặt góc và transform của clone theo lựa chọn hiện tại."""
        d_in, d_out = travel(self._data, self.choice)
        theta = math.atan2(cross2(d_in, d_out), d_in.dot(d_out))   # + = rẽ trái
        self._angle = math.pi - theta

        yaw = math.atan2(d_in.y, d_in.x)
        if self._along_y:
            yaw -= math.pi / 2

        self._clone.matrix_world = (
            Matrix.Translation(self._data["location"])
            @ Matrix.Rotation(yaw, 4, 'Z')
            @ Matrix.Diagonal(self._scale).to_4x4()
            @ Matrix.Translation(-self._joint)
        )
        mod_input(self._clone.modifiers[self._mod_name], self._angle_id).value = self._angle
        self._clone.update_tag()

    def _finish(self, context):
        for obj in context.selected_objects:
            obj.select_set(False)
        self._clone.select_set(True)
        context.view_layer.objects.active = self._clone
        self.report({'INFO'}, f"Đã tạo '{self._clone.name}', Angle = {math.degrees(self._angle):.1f}°")

    # ---- xem trước --------------------------------------------------------
    def _status(self, context):
        name = "Góc thường" if self.choice == 'NORMAL' else "Góc đối"
        text = (f"{name}: {math.degrees(self._angle):.1f}°   |   TAB: đổi góc   |   "
                "Enter / chuột trái: chốt   |   Esc / chuột phải: huỷ")
        context.workspace.status_text_set(text)
        if context.area:
            context.area.header_text_set(text)
            context.area.tag_redraw()

    def _clear_status(self, context):
        context.workspace.status_text_set(None)
        if context.area:
            context.area.header_text_set(None)

    def invoke(self, context, event):
        if not self._create(context):
            return {'CANCELLED'}
        self._clone.select_set(True)
        context.window_manager.modal_handler_add(self)
        self._status(context)
        return {'RUNNING_MODAL'}

    def modal(self, context, event):
        if event.type == 'TAB':
            if event.value == 'PRESS':
                self.choice = 'OPPOSITE' if self.choice == 'NORMAL' else 'NORMAL'
                self._apply()
                self._status(context)
            return {'RUNNING_MODAL'}

        if event.type in {'LEFTMOUSE', 'RET', 'NUMPAD_ENTER'} and event.value == 'PRESS':
            self._clear_status(context)
            self._finish(context)
            return {'FINISHED'}

        if event.type in {'RIGHTMOUSE', 'ESC'} and event.value == 'PRESS':
            self.cancel(context)
            return {'CANCELLED'}

        # cho phép xoay / pan / zoom viewport trong lúc xem trước
        if (event.type in {'MIDDLEMOUSE', 'WHEELUPMOUSE', 'WHEELDOWNMOUSE',
                           'TRACKPADPAN', 'TRACKPADZOOM', 'MOUSEMOVE'}
                or event.type.startswith(('NUMPAD_', 'NDOF_'))):
            return {'PASS_THROUGH'}
        return {'RUNNING_MODAL'}

    def cancel(self, context):
        self._clear_status(context)
        data = self._clone.data
        bpy.data.objects.remove(self._clone)
        if data and data.users == 0:
            bpy.data.batch_remove([data])

    def execute(self, context):
        if not self._create(context):
            return {'CANCELLED'}
        self._finish(context)
        return {'FINISHED'}


# ---------------------------------------------------------------- UI
class WPO_PT_connect(bpy.types.Panel):
    bl_label = "WPO Connect"
    bl_space_type = 'VIEW_3D'
    bl_region_type = 'UI'
    bl_category = "WPO"

    def draw(self, context):
        layout = self.layout
        layout.prop(context.scene, "wpo_template")
        layout.operator(WPO_OT_connect.bl_idname, text="Run", icon='PLAY')


def is_wpo_host(self, obj):
    return find_miter_modifier(obj)[0] is not None


classes = (WPO_OT_connect, WPO_PT_connect)


def register():
    for cls in classes:
        bpy.utils.register_class(cls)
    bpy.types.Scene.wpo_template = bpy.props.PointerProperty(
        name="WPO_A", type=bpy.types.Object, poll=is_wpo_host)


def unregister():
    del bpy.types.Scene.wpo_template
    for cls in reversed(classes):
        bpy.utils.unregister_class(cls)


if __name__ == "__main__":
    register()
