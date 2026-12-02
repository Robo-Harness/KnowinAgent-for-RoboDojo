import ast
import inspect
import re
import unittest

from shared_support import HARNESS_NAMES, KINDS, LIBRARY, ORDER, load

PACKAGE = LIBRARY.parents[1]
FORBIDDEN = {'open', 'eval', 'exec', 'compile', 'getattr', 'setattr', 'delattr', 'globals', 'locals', 'vars', 'dir',
             'input', 'breakpoint', 'help', 'memoryview', 'exit', 'quit'}
FORBIDDEN_ATTRS = {'tofile', 'dump', 'dumps', 'load', 'loads', 'save', 'savez', 'savetxt', 'loadtxt', 'fromfile',
                   'memmap', 'source', 'lib', 'core', 'os', 'sys', 'system', 'popen'}
PROGRAM_NAMES = {'move_to', 'set_gripper', 'check_reach', 'checkpoint', 'subgoal_done', 'get_observation',
                 'get_instruction', 'step', 'reset', 'locate', 'inspect', 'observe', 'grasp_candidates', 'run_skill',
                 'wait', 'both', 'cancel_track', 'budget_panel', 'status', 'arm_status', 'tracks', 'interact',
                 'gripper_rotation', 'wrist_yaw', 'rotation_quaternion', 'ARMS', 'PHASE', 'GRASP_OFFSET',
                 'FINGERTIP_BEYOND_GRASP_M', 'TABLE_Z', 'TOOL_AXIS', 'CLOSING_AXIS', 'WRIST_CAMERAS'}
RETIRED = ('move_contact_stage', 'move_grasp_stage', 'stage_allowance', 'elongated_grasp_geometry',
           'elongated_grasp_plan', 'axis_preserving_tilt_angles', 'contact_lift_probe', 'continue_verified_lift',
           'capture_pose_inputs', 'capture_episode_over', 'capture_origins', 'return_to_origins',
           'hold_measured_joints', 'conveyor_count')


def trees():
    return {module: ast.parse((LIBRARY / (module + '.py')).read_text()) for module in ORDER}


def functions(tree):
    return [node.name for node in tree.body if isinstance(node, ast.FunctionDef)]


def program_library_names():
    names = set(PROGRAM_NAMES)
    folder = PACKAGE / 'program' / 'library'
    for path in folder.glob('*.py') if folder.is_dir() else []:
        for node in ast.parse(path.read_text()).body:
            if isinstance(node, ast.FunctionDef):
                names.add(node.name)
            if isinstance(node, ast.Assign):
                names.update(t.id for t in node.targets if isinstance(t, ast.Name))
    return names


class LibraryContractTests(unittest.TestCase):
    def test_flat_documented_size_limited_library(self):
        files = [p for p in LIBRARY.iterdir() if p.name != '__pycache__']
        self.assertTrue(all(p.is_file() and p.suffix in ('.py', '.md') for p in files))
        self.assertLessEqual(len(files), 40)
        self.assertLessEqual(sum(p.stat().st_size for p in files), 400_000)
        self.assertEqual({p.stem for p in files if p.suffix == '.py'}, set(ORDER))
        readme = (LIBRARY / 'README.md').read_text()
        self.assertIn(' → '.join(ORDER), readme)
        for module, tree in trees().items():
            self.assertIn(module + '.py', readme)
            note = (LIBRARY / (module + '.md')).read_text()
            for heading in ('Proves', 'Does not prove', 'Evidence'):
                self.assertIn(heading, note, module)
            for name in functions(tree):
                self.assertIn('`' + name, readme, name)
                self.assertIn('`' + name, note, name)

    def test_snippet_restrictions(self):
        for module, tree in trees().items():
            with self.subTest(module=module):
                for top in tree.body:
                    constant = isinstance(top, ast.Assign) and isinstance(top.value, ast.Constant)
                    docstring = isinstance(top, ast.Expr) and isinstance(top.value, ast.Constant)
                    self.assertTrue(isinstance(top, (ast.FunctionDef, ast.Import)) or constant or docstring)
                for node in ast.walk(tree):
                    self.assertNotIsInstance(node, (ast.ClassDef, ast.Global, ast.Nonlocal, ast.ImportFrom,
                                                    ast.AsyncFunctionDef))
                    if isinstance(node, ast.Import):
                        self.assertTrue(all(alias.name in ('numpy', 'math') for alias in node.names))
                    names = []
                    if isinstance(node, ast.Name):
                        names = [node.id]
                    elif isinstance(node, ast.arg):
                        names = [node.arg]
                    elif isinstance(node, ast.keyword) and node.arg:
                        names = [node.arg]
                    elif isinstance(node, ast.Attribute):
                        names = [node.attr]
                        self.assertNotIn(node.attr, FORBIDDEN_ATTRS)
                    elif isinstance(node, ast.FunctionDef):
                        names = [node.name]
                    for name in names:
                        self.assertFalse(name.startswith('_'), name)
                        self.assertNotIn(name, FORBIDDEN)

    def test_one_namespace_without_actions_overwrites_or_collisions(self):
        ns = load()
        for name in HARNESS_NAMES:
            ns[name].assert_not_called()
        names = [name for tree in trees().values() for name in functions(tree)]
        self.assertEqual(len(names), len(set(names)))
        constants = [t.id for tree in trees().values() for n in tree.body if isinstance(n, ast.Assign)
                     for t in n.targets]
        self.assertEqual(set(names + constants) & program_library_names(), set())

    def test_checkpoints_use_host_kinds_and_motions_return_on_stall(self):
        for module, tree in trees().items():
            for node in ast.walk(tree):
                if not isinstance(node, ast.Call) or not isinstance(node.func, ast.Name):
                    continue
                if node.func.id == 'checkpoint':
                    kind = node.args[1]
                    self.assertTrue(isinstance(kind, ast.Constant) and kind.value in KINDS, (module, node.lineno))
                if node.func.id == 'move_to':
                    stall = [k for k in node.keywords if k.arg == 'on_stall']
                    expanded = [k for k in node.keywords if k.arg is None]
                    self.assertTrue(stall or expanded, (module, node.lineno))
                    for keyword in stall:
                        self.assertEqual(keyword.value.value, 'return', (module, node.lineno))
            source = (LIBRARY / (module + '.py')).read_text()
            self.assertNotIn("endswith('joint_state')", source)

    def test_no_task_names_in_code(self):
        scoring = PACKAGE / 'assets' / 'robodojo' / 'scoring'
        if not scoring.is_dir():
            self.skipTest('task list not available')
        tasks = [p.stem for p in scoring.glob('*.md') if not p.name.startswith('_')]
        code = '\n'.join((LIBRARY / (m + '.py')).read_text() for m in ORDER)
        self.assertEqual([t for t in tasks if re.search(r'\b' + re.escape(t) + r'\b', code)], [])

    def test_retained_signatures_and_retired_names(self):
        ns = load()
        expected = {
            'quat_matrix': ['quaternion'],
            'contact_ee_target': ['contact_world', 'quaternion', 'contact_offset_local'],
            'rgb_plane_point': ['observation', 'camera', 'pixel', 'height'],
            'return_joint_stage': ['arm', 'goal_joints', 'max_steps', 'remaining_steps', 'joint_increment',
                                   'tolerance', 'reserve_steps'],
            'wrist_view_quaternion': ['observation', 'arm', 'camera', 'target_world', 'view_position',
                                      'iterations', 'mount_y_tolerance'],
        }
        for name, prefix in expected.items():
            self.assertEqual(list(inspect.signature(ns[name]).parameters)[:len(prefix)], prefix)
        for name in RETIRED:
            self.assertNotIn(name, ns)
        import hashlib
        self.assertEqual(hashlib.sha256((LIBRARY / 'wrist_view.py').read_bytes()).hexdigest(),
                         'd11882dea6c9bd0d5606b8edab23b8cd5f2bc2cc1349f47e7e8eccb47797b6ed')


if __name__ == '__main__':
    unittest.main()
