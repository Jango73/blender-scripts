# ##### BEGIN GPL LICENSE BLOCK #####
#
#  This program is free software; you can redistribute it and/or
#  modify it under the terms of the GNU General Public License
#  as published by the Free Software Foundation; either version 2
#  of the License, or (at your option) any later version.
#
#  This program is distributed in the hope that it will be useful,
#  but WITHOUT ANY WARRANTY; without even the implied warranty of
#  MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the
#  GNU General Public License for more details.
#
#  You should have received a copy of the GNU General Public License
#  along with this program; if not, write to the Free Software Foundation,
#  Inc., 51 Franklin Street, Fifth Floor, Boston, MA 02110-1301, USA.
#
# ##### END GPL LICENSE BLOCK #####

bl_info = {
    "name": "Rename occurrences",
    "author": "Jango73",
    "version": (1, 0),
    "blender": (3, 0, 0),
    "description": "Find and replace text in names across scene objects and all their components",
    "category": "Object",
}

import bpy
import re

def _replace_in_name(name, find_text, replace_text, case_sensitive=True):
    if not find_text:
        return name
    if case_sensitive:
        return name.replace(find_text, replace_text)
    # Case-insensitive replace while preserving replacement text as provided
    pattern = re.compile(re.escape(find_text), re.IGNORECASE)
    return pattern.sub(lambda _match: replace_text, name)

# -----------------------------------------------------------------------------

def _replace_in_data_path(data_path, find_text, replace_text, case_sensitive):
    """Replace text only inside quoted names in an animation data path.

    Example: pose.bones["Old_Bone"].location becomes pose.bones["New_Bone"].location
    while RNA property names such as location are left untouched.
    """
    if not data_path or not find_text:
        return data_path
    pattern = re.compile(r'"((?:[^"\\]|\\.)*)"')

    def _replace_match(match):
        value = match.group(1)
        return '"' + _replace_in_name(value, find_text, replace_text, case_sensitive) + '"'

    return pattern.sub(_replace_match, data_path)

# -----------------------------------------------------------------------------

def _rename_attr(obj, attr, find_text, replace_text, case_sensitive, stats):
    if obj is None or not hasattr(obj, attr):
        return
    try:
        old = getattr(obj, attr)
    except Exception:
        return
    if not isinstance(old, str):
        return
    new = _replace_in_name(old, find_text, replace_text, case_sensitive)
    if new != old:
        try:
            setattr(obj, attr, new)
            stats[0] += 1
        except Exception:
            stats[1] += 1

# -----------------------------------------------------------------------------

def _rename_custom_prop_keys(id_block, find_text, replace_text, case_sensitive, stats):
    # Rename custom property keys on an ID/bone-like object that supports .keys() and item access.
    if id_block is None:
        return
    try:
        keys = list(id_block.keys())
    except Exception:
        return

    # Only user-facing keys; skip Blender internals
    internal = {'_RNA_UI', 'cycles', 'cycles_visibility', 'pov'}
    for key in keys:
        if key in internal:
            continue
        new_key = _replace_in_name(key, find_text, replace_text, case_sensitive)
        if new_key == key:
            continue
        try:
            # Avoid overwriting existing different key
            if new_key in id_block.keys():
                # If target exists, skip to avoid data loss
                stats[1] += 1
                continue
            value = id_block.get(key)
            # Preserve UI/rna/overridable when possible (ID types)
            ui_data = None
            is_overridable = False
            has_ui = hasattr(id_block, "id_properties_ui") and hasattr(id_block, "property_overridable_library_set")
            if has_ui:
                try:
                    ui = id_block.id_properties_ui(key)
                    # copy ui settings
                    ui_data = {}
                    for prop_name in ("description", "min", "max", "soft_min", "soft_max", "step", "precision", "default", "subtype"):
                        try:
                            ui_data[prop_name] = getattr(ui, prop_name)
                        except Exception:
                            pass
                except Exception:
                    ui_data = None
                try:
                    is_overridable = id_block.is_property_overridable_library('["' + key + '"]')
                except Exception:
                    is_overridable = False

            id_block[new_key] = value
            if has_ui:
                try:
                    ui_new = id_block.id_properties_ui(new_key)
                    if ui_data:
                        # update_from-like manual copy; only set safe fields
                        for k, v in ui_data.items():
                            try:
                                setattr(ui_new, k, v)
                            except Exception:
                                pass
                    id_block.property_overridable_library_set('["' + new_key + '"]', is_overridable)
                except Exception:
                    pass

            del id_block[key]
            stats[0] += 1
        except Exception:
            stats[1] += 1

# -----------------------------------------------------------------------------

def _rename_animdata(anim_data, find_text, replace_text, case_sensitive, stats):
    if anim_data is None:
        return
    action = getattr(anim_data, "action", None)
    if action:
        _rename_attr(action, "name", find_text, replace_text, case_sensitive, stats)
        # fcurve group names
        try:
            for g in action.groups:
                _rename_attr(g, "name", find_text, replace_text, case_sensitive, stats)
        except Exception:
            pass
        # data_path can contain quoted names like pose.bones["Bone"]
        try:
            for fc in action.fcurves:
                old = fc.data_path
                new = _replace_in_data_path(old, find_text, replace_text, case_sensitive)
                if new != old:
                    try:
                        fc.data_path = new
                        stats[0] += 1
                    except Exception:
                        stats[1] += 1
        except Exception:
            pass

        # Pose markers (called action markers in newer Blender versions)
        try:
            markers = getattr(action, "pose_markers", None)
            if markers is None:
                markers = getattr(action, "markers", None)
            if markers:
                for marker in markers:
                    _rename_attr(marker, "name", find_text, replace_text, case_sensitive, stats)
        except Exception:
            pass

    # NLA tracks/strips
    try:
        for track in anim_data.nla_tracks:
            _rename_attr(track, "name", find_text, replace_text, case_sensitive, stats)
            for strip in track.strips:
                _rename_attr(strip, "name", find_text, replace_text, case_sensitive, stats)
                # strip.action already handled if referenced, but rename anyway
                if strip.action:
                    _rename_attr(strip.action, "name", find_text, replace_text, case_sensitive, stats)
    except Exception:
        pass

    # Drivers (object/ID animation_data.drivers)
    try:
        for fc in anim_data.drivers:
            old = fc.data_path
            new = _replace_in_data_path(old, find_text, replace_text, case_sensitive)
            if new != old:
                try:
                    fc.data_path = new
                    stats[0] += 1
                except Exception:
                    stats[1] += 1
            # driver variables
            try:
                drv = fc.driver
                if drv:
                    for var in drv.variables:
                        _rename_attr(var, "name", find_text, replace_text, case_sensitive, stats)
                        for targ in var.targets:
                            _rename_attr(targ, "bone_target", find_text, replace_text, case_sensitive, stats)
                            if isinstance(targ.data_path, str):
                                targ.data_path = _replace_in_data_path(
                                    targ.data_path, find_text, replace_text, case_sensitive
                                )
            except Exception:
                pass
    except Exception:
        pass

# -----------------------------------------------------------------------------

def _rename_node_tree(node_tree, find_text, replace_text, case_sensitive, stats, visited):
    if node_tree is None:
        return
    try:
        nid = node_tree.as_pointer()
    except Exception:
        nid = id(node_tree)
    if nid in visited:
        return
    visited.add(nid)

    _rename_attr(node_tree, "name", find_text, replace_text, case_sensitive, stats)
    _rename_custom_prop_keys(node_tree, find_text, replace_text, case_sensitive, stats)
    _rename_animdata(getattr(node_tree, "animation_data", None), find_text, replace_text, case_sensitive, stats)

    try:
        nodes = node_tree.nodes
    except Exception:
        return

    for node in nodes:
        _rename_attr(node, "name", find_text, replace_text, case_sensitive, stats)
        _rename_attr(node, "label", find_text, replace_text, case_sensitive, stats)
        # Node groups
        try:
            if hasattr(node, "node_tree") and node.node_tree:
                _rename_node_tree(node.node_tree, find_text, replace_text, case_sensitive, stats, visited)
        except Exception:
            pass
        # Image nodes etc.
        try:
            if hasattr(node, "image") and node.image:
                _rename_attr(node.image, "name", find_text, replace_text, case_sensitive, stats)
        except Exception:
            pass

    # Inputs/outputs (node tree interface sockets and node sockets)
    try:
        for inp in node_tree.inputs:
            _rename_attr(inp, "name", find_text, replace_text, case_sensitive, stats)
    except Exception:
        pass
    try:
        for out in node_tree.outputs:
            _rename_attr(out, "name", find_text, replace_text, case_sensitive, stats)
    except Exception:
        pass
    # Blender 4+ interface
    try:
        if hasattr(node_tree, "interface") and node_tree.interface:
            for item in node_tree.interface.items_tree:
                _rename_attr(item, "name", find_text, replace_text, case_sensitive, stats)
    except Exception:
        pass

# -----------------------------------------------------------------------------

def _rename_material(mat, find_text, replace_text, case_sensitive, stats, visited):
    if mat is None:
        return
    try:
        mid = mat.as_pointer()
    except Exception:
        mid = id(mat)
    if mid in visited:
        return
    visited.add(mid)
    _rename_attr(mat, "name", find_text, replace_text, case_sensitive, stats)
    _rename_custom_prop_keys(mat, find_text, replace_text, case_sensitive, stats)
    _rename_animdata(getattr(mat, "animation_data", None), find_text, replace_text, case_sensitive, stats)
    try:
        if mat.use_nodes and mat.node_tree:
            _rename_node_tree(mat.node_tree, find_text, replace_text, case_sensitive, stats, visited)
    except Exception:
        pass

# -----------------------------------------------------------------------------

def _rename_data_block(data, find_text, replace_text, case_sensitive, stats, visited):
    if data is None:
        return
    try:
        did = data.as_pointer()
    except Exception:
        did = id(data)
    if did in visited:
        return
    visited.add(did)

    _rename_attr(data, "name", find_text, replace_text, case_sensitive, stats)
    _rename_custom_prop_keys(data, find_text, replace_text, case_sensitive, stats)
    _rename_animdata(getattr(data, "animation_data", None), find_text, replace_text, case_sensitive, stats)

    # UV maps / vertex colors / color attributes
    for coll_name in ("uv_layers", "vertex_colors", "color_attributes", "attributes"):
        try:
            coll = getattr(data, coll_name, None)
            if coll:
                for item in coll:
                    _rename_attr(item, "name", find_text, replace_text, case_sensitive, stats)
        except Exception:
            pass

    # Shape keys on mesh/curve/lattice data
    try:
        if hasattr(data, "shape_keys") and data.shape_keys:
            sk = data.shape_keys
            _rename_attr(sk, "name", find_text, replace_text, case_sensitive, stats)
            _rename_animdata(getattr(sk, "animation_data", None), find_text, replace_text, case_sensitive, stats)
            for kb in sk.key_blocks:
                _rename_attr(kb, "name", find_text, replace_text, case_sensitive, stats)
    except Exception:
        pass

    # Materials on mesh/curve etc
    try:
        if hasattr(data, "materials"):
            for mat in data.materials:
                if mat:
                    _rename_material(mat, find_text, replace_text, case_sensitive, stats, visited)
    except Exception:
        pass

# -----------------------------------------------------------------------------

def _rename_object_components(obj, find_text, replace_text, case_sensitive, stats, visited):
    # Vertex groups
    try:
        for vg in obj.vertex_groups:
            _rename_attr(vg, "name", find_text, replace_text, case_sensitive, stats)
    except Exception:
        pass

    # Modifiers
    try:
        for mod in obj.modifiers:
            _rename_attr(mod, "name", find_text, replace_text, case_sensitive, stats)
            # Rename known string reference properties on modifiers (vertex groups, uv maps, etc.)
            for prop in mod.bl_rna.properties:
                ident = prop.identifier
                if ident in {"rna_type", "name", "type"}:
                    continue
                if getattr(prop, "type", None) != 'STRING':
                    continue
                # Only rename reference-like properties to avoid corrupting paths/settings
                if ident in {
                    "vertex_group", "vertex_group_a", "vertex_group_b",
                    "uv_layer", "uv_map", "uv_layer_name",
                    "mask_vertex_group", "corrective_vertex_group",
                    "vertex_group_stretch", "vertex_group_use",
                    "vertex_group_name", "bone_group", "vgname",
                    "defgrp_name", "skin_vertex_group", "target_vertex_group",
                    "pin_vertex_group", "density_vertex_group", "field_vertex_group",
                    "face_map_name", "face_map", "skeleton_vertex_group",
                    "output_vertex_group_name", "invert_vertex_group",
                    "control_vertex_group", "vertex_group_swap",
                    "vertex_group_invert",
                }:
                    try:
                        old = getattr(mod, ident)
                        if isinstance(old, str):
                            new = _replace_in_name(old, find_text, replace_text, case_sensitive)
                            if new != old:
                                setattr(mod, ident, new)
                                stats[0] += 1
                    except Exception:
                        pass
    except Exception:
        pass

    # Constraints (object)
    try:
        for con in obj.constraints:
            _rename_attr(con, "name", find_text, replace_text, case_sensitive, stats)
            try:
                if hasattr(con, "subtarget"):
                    old = con.subtarget
                    new = _replace_in_name(old, find_text, replace_text, case_sensitive)
                    if new != old:
                        con.subtarget = new
                        stats[0] += 1
            except Exception:
                pass
    except Exception:
        pass

    # Shape keys
    try:
        if obj.data and hasattr(obj.data, "shape_keys") and obj.data.shape_keys:
            sk = obj.data.shape_keys
            _rename_attr(sk, "name", find_text, replace_text, case_sensitive, stats)
            _rename_animdata(getattr(sk, "animation_data", None), find_text, replace_text, case_sensitive, stats)
            for kb in sk.key_blocks:
                _rename_attr(kb, "name", find_text, replace_text, case_sensitive, stats)
    except Exception:
        pass

    # Particle systems
    try:
        for ps in obj.particle_systems:
            _rename_attr(ps, "name", find_text, replace_text, case_sensitive, stats)
            try:
                if ps.settings:
                    _rename_attr(ps.settings, "name", find_text, replace_text, case_sensitive, stats)
                    _rename_animdata(getattr(ps.settings, "animation_data", None), find_text, replace_text, case_sensitive, stats)
            except Exception:
                pass
            # vertex group refs
            for attr in dir(ps):
                if attr.startswith("vertex_group_"):
                    try:
                        old = getattr(ps, attr)
                        if isinstance(old, str):
                            new = _replace_in_name(old, find_text, replace_text, case_sensitive)
                            if new != old:
                                setattr(ps, attr, new)
                                stats[0] += 1
                    except Exception:
                        pass
    except Exception:
        pass

    # Materials (slot names follow their material, so rename the material itself)
    try:
        for slot in obj.material_slots:
            if slot.material:
                _rename_material(slot.material, find_text, replace_text, case_sensitive, stats, visited)
    except Exception:
        pass

    # Animation data
    _rename_animdata(getattr(obj, "animation_data", None), find_text, replace_text, case_sensitive, stats)

    # Custom props
    _rename_custom_prop_keys(obj, find_text, replace_text, case_sensitive, stats)

    # Armature bones/pose bones
    if obj.type == 'ARMATURE' and obj.data:
        arm = obj.data
        _rename_attr(arm, "name", find_text, replace_text, case_sensitive, stats)
        _rename_animdata(getattr(arm, "animation_data", None), find_text, replace_text, case_sensitive, stats)
        _rename_custom_prop_keys(arm, find_text, replace_text, case_sensitive, stats)

        try:
            for bone in arm.bones:
                _rename_attr(bone, "name", find_text, replace_text, case_sensitive, stats)
        except Exception:
            pass
        # Bone collections (Blender 4+) / bone groups (Blender 3)
        try:
            if hasattr(arm, "collections"):
                for col in arm.collections:
                    _rename_attr(col, "name", find_text, replace_text, case_sensitive, stats)
        except Exception:
            pass
        try:
            for bg in obj.pose.bone_groups:
                _rename_attr(bg, "name", find_text, replace_text, case_sensitive, stats)
        except Exception:
            pass
        try:
            for pbone in obj.pose.bones:
                _rename_attr(pbone, "name", find_text, replace_text, case_sensitive, stats)
                _rename_custom_prop_keys(pbone, find_text, replace_text, case_sensitive, stats)
                for con in pbone.constraints:
                    _rename_attr(con, "name", find_text, replace_text, case_sensitive, stats)
                    try:
                        if hasattr(con, "subtarget"):
                            old = con.subtarget
                            new = _replace_in_name(old, find_text, replace_text, case_sensitive)
                            if new != old:
                                con.subtarget = new
                                stats[0] += 1
                    except Exception:
                        pass
        except Exception:
            pass

# -----------------------------------------------------------------------------

def _rename_object(obj, find_text, replace_text, case_sensitive, stats, visited):
    if obj is None:
        return
    try:
        oid = obj.as_pointer()
    except Exception:
        oid = id(obj)
    if oid in visited:
        return
    visited.add(oid)

    _rename_attr(obj, "name", find_text, replace_text, case_sensitive, stats)
    _rename_object_components(obj, find_text, replace_text, case_sensitive, stats, visited)

    # Object data
    try:
        if obj.data:
            _rename_data_block(obj.data, find_text, replace_text, case_sensitive, stats, visited)
    except Exception:
        pass

# -----------------------------------------------------------------------------

def _collect_scene_objects(scene):
    objs = []
    seen = set()
    def add_obj(o):
        if not o:
            return
        try:
            ptr = o.as_pointer()
        except Exception:
            ptr = id(o)
        if ptr in seen:
            return
        seen.add(ptr)
        objs.append(o)
    for o in scene.objects:
        add_obj(o)
    # also ensure objects in scene collections are included
    def walk(col):
        for o in col.objects:
            add_obj(o)
        for c in col.children:
            walk(c)
    walk(scene.collection)
    return objs

# -----------------------------------------------------------------------------

def _collect_scene_collections(scene):
    cols = []
    seen = set()
    def walk(col):
        try:
            ptr = col.as_pointer()
        except Exception:
            ptr = id(col)
        if ptr in seen:
            return
        seen.add(ptr)
        cols.append(col)
        for c in col.children:
            walk(c)
    walk(scene.collection)
    return cols

# -----------------------------------------------------------------------------

def renameOccurrences(self, context):
    find_text = context.scene.rename_occurrences.find_text
    replace_text = context.scene.rename_occurrences.replace_text
    case_sensitive = context.scene.rename_occurrences.case_sensitive
    scope = context.scene.rename_occurrences.scope

    if not find_text:
        self.report({'WARNING'}, "Find text is empty")
        return {'CANCELLED'}

    stats = [0, 0]  # renamed, errors/skipped
    visited = set()

    if scope == 'SELECTED':
        objects = list(context.selected_objects)
        collections = []
        scenes = []
        worlds = []
    elif scope == 'SCENE':
        scene = context.scene
        objects = _collect_scene_objects(scene)
        collections = _collect_scene_collections(scene)
        scenes = [scene]
        worlds = [scene.world] if scene.world else []
    else:  # ALL
        objects = list(bpy.data.objects)
        collections = list(bpy.data.collections)
        scenes = list(bpy.data.scenes)
        worlds = list(bpy.data.worlds)

    # Rename collections
    for col in collections:
        _rename_attr(col, "name", find_text, replace_text, case_sensitive, stats)
        _rename_custom_prop_keys(col, find_text, replace_text, case_sensitive, stats)

    # Rename worlds
    for world in worlds:
        if not world:
            continue
        _rename_attr(world, "name", find_text, replace_text, case_sensitive, stats)
        _rename_custom_prop_keys(world, find_text, replace_text, case_sensitive, stats)
        _rename_animdata(getattr(world, "animation_data", None), find_text, replace_text, case_sensitive, stats)
        try:
            if world.node_tree:
                _rename_node_tree(world.node_tree, find_text, replace_text, case_sensitive, stats, visited)
        except Exception:
            pass

    # Rename scenes
    for scn in scenes:
        _rename_attr(scn, "name", find_text, replace_text, case_sensitive, stats)
        _rename_custom_prop_keys(scn, find_text, replace_text, case_sensitive, stats)
        _rename_animdata(getattr(scn, "animation_data", None), find_text, replace_text, case_sensitive, stats)
        try:
            for marker in scn.timeline_markers:
                _rename_attr(marker, "name", find_text, replace_text, case_sensitive, stats)
        except Exception:
            pass
        try:
            for vl in scn.view_layers:
                _rename_attr(vl, "name", find_text, replace_text, case_sensitive, stats)
        except Exception:
            pass
        try:
            if scn.node_tree:
                _rename_node_tree(scn.node_tree, find_text, replace_text, case_sensitive, stats, visited)
        except Exception:
            pass

    # Rename objects and all their components
    for obj in objects:
        _rename_object(obj, find_text, replace_text, case_sensitive, stats, visited)

    # Also rename common datablocks globally when ALL scope (materials/images/textures/node groups/actions etc.)
    if scope == 'ALL':
        # Materials not attached may still exist
        for mat in bpy.data.materials:
            _rename_material(mat, find_text, replace_text, case_sensitive, stats, visited)
        for img in bpy.data.images:
            _rename_attr(img, "name", find_text, replace_text, case_sensitive, stats)
        for ng in bpy.data.node_groups:
            _rename_node_tree(ng, find_text, replace_text, case_sensitive, stats, visited)
        for ac in bpy.data.actions:
            _rename_attr(ac, "name", find_text, replace_text, case_sensitive, stats)
            try:
                for g in ac.groups:
                    _rename_attr(g, "name", find_text, replace_text, case_sensitive, stats)
            except Exception:
                pass
        for txt in bpy.data.texts:
            _rename_attr(txt, "name", find_text, replace_text, case_sensitive, stats)
        for arm in bpy.data.armatures:
            _rename_data_block(arm, find_text, replace_text, case_sensitive, stats, visited)
        for me in bpy.data.meshes:
            _rename_data_block(me, find_text, replace_text, case_sensitive, stats, visited)
        for cu in bpy.data.curves:
            _rename_data_block(cu, find_text, replace_text, case_sensitive, stats, visited)
        for la in bpy.data.lights:
            _rename_data_block(la, find_text, replace_text, case_sensitive, stats, visited)
        for ca in bpy.data.cameras:
            _rename_data_block(ca, find_text, replace_text, case_sensitive, stats, visited)
        for pal in bpy.data.palettes:
            _rename_attr(pal, "name", find_text, replace_text, case_sensitive, stats)
        for pc in getattr(bpy.data, "particles", []):
            _rename_attr(pc, "name", find_text, replace_text, case_sensitive, stats)
            _rename_animdata(getattr(pc, "animation_data", None), find_text, replace_text, case_sensitive, stats)
        for lt in bpy.data.lattices:
            _rename_data_block(lt, find_text, replace_text, case_sensitive, stats, visited)
        for mb in bpy.data.metaballs:
            _rename_data_block(mb, find_text, replace_text, case_sensitive, stats, visited)
        for sp in getattr(bpy.data, "speakers", []):
            _rename_data_block(sp, find_text, replace_text, case_sensitive, stats, visited)
        for vl in getattr(bpy.data, "volumes", []):
            _rename_data_block(vl, find_text, replace_text, case_sensitive, stats, visited)
        for cf in getattr(bpy.data, "cache_files", []):
            _rename_attr(cf, "name", find_text, replace_text, case_sensitive, stats)
        for lin in getattr(bpy.data, "linestyles", []):
            _rename_attr(lin, "name", find_text, replace_text, case_sensitive, stats)
            _rename_animdata(getattr(lin, "animation_data", None), find_text, replace_text, case_sensitive, stats)
        for ms in getattr(bpy.data, "movieclips", []):
            _rename_attr(ms, "name", find_text, replace_text, case_sensitive, stats)
        for snd in getattr(bpy.data, "sounds", []):
            _rename_attr(snd, "name", find_text, replace_text, case_sensitive, stats)
            _rename_attr(snd, "filepath", find_text, replace_text, case_sensitive, stats)
        for fnt in getattr(bpy.data, "fonts", []):
            _rename_attr(fnt, "name", find_text, replace_text, case_sensitive, stats)
            _rename_attr(fnt, "filepath", find_text, replace_text, case_sensitive, stats)
        for wk in bpy.data.workspaces:
            _rename_attr(wk, "name", find_text, replace_text, case_sensitive, stats)

    msg = f"Renamed {stats[0]} occurrence(s)"
    if stats[1]:
        msg += f", {stats[1]} skipped/error(s)"
    self.report({'INFO'}, msg)
    return {'FINISHED'}


class RenameOccurrencesProperties(bpy.types.PropertyGroup):
    find_text: bpy.props.StringProperty(
        name="Find",
        description="Text to find in names",
        default="",
    )
    replace_text: bpy.props.StringProperty(
        name="Replace",
        description="Replacement text",
        default="",
    )
    case_sensitive: bpy.props.BoolProperty(
        name="Case sensitive",
        description="Match case when searching",
        default=True,
    )
    scope: bpy.props.EnumProperty(
        name="Scope",
        description="Where to rename occurrences",
        items=[
            ('SELECTED', "Selected objects", "Rename in selected objects and their components"),
            ('SCENE', "Current scene", "Rename in current scene objects/collections/components"),
            ('ALL', "Whole file", "Rename across all datablocks in the file"),
        ],
        default='SCENE',
    )


class OBJECT_OT_RenameOccurrences(bpy.types.Operator):
    """Rename Occurrences"""
    bl_idname = "object.rename_occurrences"
    bl_label = "Rename occurrences"
    bl_description = "Rename a text string in names across scene objects and all their components"
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        return renameOccurrences(self, context)


# -----------------------------------------------------------------------------

class OBJECT_PT_RenameOccurrences(bpy.types.Panel):
    """Rename occurrences panel"""
    bl_idname = "OBJECT_PT_RenameOccurrences"
    bl_label = "Rename occurrences"
    bl_space_type = 'VIEW_3D'
    bl_region_type = 'UI'
    bl_category = "Rename"
    bl_options = {'DEFAULT_CLOSED'}

    @classmethod
    def poll(cls, context):
        return True

    def draw(self, context):
        layout = self.layout
        props = context.scene.rename_occurrences

        box = layout.box()
        box.label(text="Find / Replace", icon='SORTALPHA')
        box.prop(props, "find_text")
        box.prop(props, "replace_text")
        box.prop(props, "case_sensitive")
        box.prop(props, "scope")
        box.separator()
        box.operator("object.rename_occurrences", text="Rename all occurrences")


# -----------------------------------------------------------------------------

def register():
    bpy.utils.register_class(RenameOccurrencesProperties)
    bpy.types.Scene.rename_occurrences = bpy.props.PointerProperty(type=RenameOccurrencesProperties)
    bpy.utils.register_class(OBJECT_OT_RenameOccurrences)
    bpy.utils.register_class(OBJECT_PT_RenameOccurrences)


def unregister():
    bpy.utils.unregister_class(OBJECT_PT_RenameOccurrences)
    bpy.utils.unregister_class(OBJECT_OT_RenameOccurrences)
    del bpy.types.Scene.rename_occurrences
    bpy.utils.unregister_class(RenameOccurrencesProperties)


if __name__ == "__main__":
    register()
