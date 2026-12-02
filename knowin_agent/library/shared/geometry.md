# geometry.py

Pure geometry for every other module: rotations, rigid points, calibrated pixel rays, two-view
triangulation and reprojection. World metres, quaternions `[w, x, y, z]`, angles in degrees. No dependencies,
no robot calls.

## Functions

- `quat_matrix(quaternion)`: 3×3 rotation of a finite nonzero wxyz quaternion.
- `contact_ee_target(contact_world, quaternion, contact_offset_local)`: `contact − R·offset`
  for an arbitrary rigid reference. Ordinary grasps use `move_to(..., frame='grasp')` instead.
- `rgb_plane_point(observation, camera, pixel, height)`: pixel ray meets world `z = height`.
  Same result as `ray_plane_point(..., [0, 0, height], [0, 0, 1])`.
- `finite_vector(values, size, name)`: validated float vector (raises `ValueError`).
- `wrap_degrees(angle)`: wrap to [-180, 180).
- `axis_error_deg(heading_a, heading_b, period=180.0)`: unsigned heading difference modulo `period`
  (180 for an undirected axis, 90 for a square, 360 for a direction).
- `proper_rotation(rotation)`: validated orthonormal 3×3 with determinant +1.
- `camera_matrices(observation, camera)`: `(intrinsics, camera_to_world)` of one calibrated camera.
- `pixel_ray(observation, camera, pixel)`: `(camera origin, unit direction)` of a native-resolution pixel.
- `ray_plane_point(observation, camera, pixel, plane_point, plane_normal)`: intersection with any measured
  plane (for example a tilted face from `inspect('support_plane')`). Parallel or behind-camera intersections
  raise `RuntimeError`.
- `triangulate_pixels(observation_a, camera_a, pixel_a, observation_b, camera_b, pixel_b, max_ray_gap_m=0.003,
  min_ray_angle_deg=5.0)`: closest point of two rays. Each view uses its own observation, so a camera that moved
  between the two views is handled. Status `triangulated` | `insufficient_parallax` (ray angle below the
  minimum) | `behind_camera` (closest point behind a camera) | `inconsistent_rays` (gap above the maximum),
  with `xyz` (None unless triangulated), `ray_gap_m`, `ray_angle_deg`.
- `project_world_point(observation, camera, xyz)`: `{'status': 'projected' | 'behind_camera', 'pixel'}`, for
  checking a triangulated or predicted point against a fresh image.

## Proves / Does not prove

**Proves:** the arithmetic of the calibrated pinhole model, given the observation's calibration.
**Does not prove:** that two pixels show the same physical feature (ray agreement is not a correct match), that
a supplied plane height or normal is right, or anything about reachability or contact. A wrong height or a
wrong pixel gives a plausible wrong point.

## Evidence

| Source | Use | Test runs |
| --- | --- | --- |
| shared `geometry.py` | 70 includes in 22 tasks; `rgb_plane_point` 361 call sites in 20 tasks, `quat_matrix` 38 in 4 | Champion runs of 20 tasks |
| insert_tubes `rack_geometry` (`triangulate_static_feature`, `project_world_feature`) | 61 calls; parallax-angle check kept | 100×3 |
| play_Xylophone `triangulate_image_point` | 17 calls; ray-gap check and "agreement is not a match" note kept | 100×3 |
| deposit_coin `coin_ray_plane` | arbitrary-plane intersection | 100/20/100 |
| play_stacking_toy `face_bore_point`, `triangulate_ring_hole` | plane-normal-aware intersection (proposal P8) | 60/100/100 |
| plug_in_charger `charger_pixel_on_x_plane` | vertical-plane intersection | 100×3 |

Proposal P7 (two-view helper with gap/parallax/degeneracy checks) and P8 (normal-aware ray-plane) are adopted
here. Offline tests: `tests/shared_library/test_shared_geometry.py`.
