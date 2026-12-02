"""Labels, stop guards, budget reserve and compact receipts. Include geometry first. Moves nothing.

checkpoint() kinds are only 'mark', 'native_reserve', 'pose' and 'lift_retained'; a bool is not a kind.
Use guard() for a computed condition.
"""
import math

LABEL_CHARACTERS = 'ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789_-'


def unique_label(label, max_len=40, registry={}):
    """Checkpoint-safe name: [A-Za-z0-9_-], at most max_len characters, never repeated in this namespace."""
    if isinstance(max_len, bool) or not isinstance(max_len, int) or not 8 <= max_len <= 40:
        raise ValueError('max_len must be an integer in [8, 40]')
    issued = registry.setdefault('issued', set())
    counters = registry.setdefault('counters', {})
    text = ''.join(c if c in LABEL_CHARACTERS else '_' for c in str(label)).strip('_') or 'label'
    count = counters.get(text, 0)
    while True:
        count += 1
        suffix = '_' + str(count)
        name = text[:max_len - len(suffix)] + suffix
        if name not in issued:
            break
    counters[text] = count
    issued.add(name)
    return name


def guard(name, condition, **evidence):
    """Stop the program (RuntimeError) with the evidence when condition is falsy; replaces bool checkpoints."""
    if not condition:
        details = ' '.join(key + '=' + str(evidence[key]) for key in sorted(evidence))
        raise RuntimeError(('guard_failed: ' + str(name) + ' ' + details).strip())
    return {'guard': str(name), 'passed': True}


def whole_count(value, name, minimum=0):
    """Validated integer count (native actions, ticks, intervals)."""
    number = float(value)
    if not math.isfinite(number) or not number.is_integer() or number < minimum:
        raise ValueError(name + ' must be an integer >= ' + str(minimum))
    return int(number)


def native_used():
    """Native actions used so far in this episode (budget_panel)."""
    return int(budget_panel()['native_steps_used'])


def reserve_check(label, need_native, margin=10):
    """Need = this step + the panel's way-back estimate + margin; 'ok' also passes a native_reserve checkpoint."""
    panel = budget_panel()
    need = (whole_count(need_native, 'need_native') + whole_count(margin, 'margin')
            + int(panel.get('return_to_origin_estimate') or 0))
    remaining = panel.get('native_steps_remaining')
    if remaining is not None and int(remaining) < need:
        return {'status': 'insufficient', 'need': need, 'remaining': int(remaining)}
    checkpoint(unique_label(label), 'native_reserve', min_remaining=int(need))
    return {'status': 'ok', 'need': need, 'remaining': remaining}


def reserve_option(reserve_native):
    """{'reserve_native': N} for move_to/set_gripper/pick, or {} when None."""
    if reserve_native is None:
        return {}
    return {'reserve_native': whole_count(reserve_native, 'reserve_native')}


def stage_brief(result):
    """Compact copy of a move/gripper result: status, actual_xyz, position_error_mm, calls (+ gripper fields)."""
    if not isinstance(result, dict):
        return result
    keys = ('status', 'actual_xyz', 'position_error_mm', 'calls', 'width', 'holding', 'opening', 'reason')
    brief = {key: result[key] for key in keys if result.get(key) is not None}
    if isinstance(brief.get('actual_xyz'), (list, tuple)) or hasattr(brief.get('actual_xyz'), 'tolist'):
        brief['actual_xyz'] = [round(float(v), 4) for v in brief['actual_xyz']]
    return brief


def motion_ok(result, allowed=('tracking_reached',)):
    """True when a move result's status is one of the allowed statuses."""
    return isinstance(result, dict) and result.get('status') in allowed
