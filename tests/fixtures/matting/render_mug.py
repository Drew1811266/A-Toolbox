"""Render the original mug and its antialiased alpha with Blender in background mode."""

import math
import sys
from pathlib import Path

import bpy
from mathutils import Vector

# Blender --background --factory-startup --python render_mug.py -- <output.png>
target = Path(sys.argv[sys.argv.index("--") + 1]).resolve()
bpy.ops.wm.read_factory_settings(use_empty=True)
scene = bpy.context.scene


def material(name, color, roughness):
    mat = bpy.data.materials.new(name)
    bsdf = mat.node_tree.nodes.get("Principled BSDF")
    bsdf.inputs["Base Color"].default_value = (*color, 1)
    bsdf.inputs["Roughness"].default_value = roughness
    return mat


glaze = material("Blue ceramic glaze", (0.048, 0.22, 0.37), 0.27)
clay = material("Unglazed foot", (0.46, 0.29, 0.15), 0.64)
# Revolve the cross section from the outer foot, over the lip and down the inner wall.
profile = [
    (0.02, 0.03),
    (0.64, 0.03),
    (0.72, 0.07),
    (0.74, 0.22),
    (0.80, 0.24),
    (0.82, 0.31),
    (0.91, 1.65),
    (0.90, 1.71),
    (0.86, 1.72),
    (0.83, 1.66),
    (0.71, 0.34),
    (0.66, 0.27),
    (0.02, 0.27),
]
steps = 96
verts = [
    (r * math.cos(math.tau * i / steps), r * math.sin(math.tau * i / steps), z)
    for r, z in profile
    for i in range(steps)
]
faces = [
    (
        j * steps + i,
        j * steps + (i + 1) % steps,
        (j + 1) * steps + (i + 1) % steps,
        (j + 1) * steps + i,
    )
    for j in range(len(profile) - 1)
    for i in range(steps)
]
mesh = bpy.data.meshes.new("Ceramic")
mesh.from_pydata(verts, [], faces)
cup = bpy.data.objects.new("Cup", mesh)
scene.collection.objects.link(cup)
cup.data.materials.append(glaze)
cup.data.materials.append(clay)
for face in mesh.polygons:
    face.use_smooth = True
    face.material_index = int(face.index < 4 * steps)
curve = bpy.data.curves.new("Rounded handle", "CURVE")
curve.dimensions = "3D"
curve.resolution_u = 24
curve.bevel_depth = 0.11
curve.bevel_resolution = 7
spline = curve.splines.new("BEZIER")
points = [
    (0.79, 0, 1.44),
    (1.34, 0, 1.47),
    (1.54, 0, 1.13),
    (1.35, 0, 0.73),
    (0.79, 0, 0.54),
]
spline.bezier_points.add(len(points) - 1)
for p, coords in zip(spline.bezier_points, points):
    p.co = coords
    p.handle_left_type = p.handle_right_type = "AUTO"
handle = bpy.data.objects.new("Handle", curve)
scene.collection.objects.link(handle)
handle.data.materials.append(glaze)


def aim(obj, point):
    obj.rotation_euler = (
        (Vector(point) - obj.location).to_track_quat("-Z", "Y").to_euler()
    )


for pos, power, size in [
    ((-3, -4, 5), 420, 4),
    ((3, -1, 3), 210, 2.6),
    ((-1, 4, 4), 360, 3),
]:
    bpy.ops.object.light_add(type="AREA", location=pos)
    light = bpy.context.object
    light.data.energy = power
    light.data.shape = "DISK"
    light.data.size = size
    aim(light, (0, 0, 0.9))
bpy.ops.object.camera_add(location=(2.3, -7.1, 3.55))
camera = bpy.context.object
aim(camera, (0.32, 0, 0.87))
camera.data.type = "ORTHO"
camera.data.ortho_scale = 3.35
scene.camera = camera
scene.world = bpy.data.worlds.new("Soft studio ambient")
scene.world.color = (0.3, 0.3, 0.3)
scene.render.engine = "CYCLES"
scene.cycles.device = "CPU"
scene.cycles.samples = 32
scene.cycles.seed = 1
scene.render.film_transparent = True
scene.render.resolution_x = 640
scene.render.resolution_y = 512
scene.render.resolution_percentage = 100
scene.render.image_settings.file_format = "PNG"
scene.render.image_settings.color_mode = "RGBA"
scene.render.filepath = str(target)
bpy.ops.render.render(write_still=True)
