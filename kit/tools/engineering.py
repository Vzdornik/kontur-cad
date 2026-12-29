"""Shared card, matrix and geometry checks. No CAD or NumPy dependency."""
import json
import math


class Unverified(ValueError):
    """No geometric conclusion may be made."""


def require(condition, reason):
    if not condition:
        raise Unverified(reason)


def number(value):
    """Finite scalar representable by the measuring kernel. Excludes bool."""
    if type(value) not in (int, float):
        return False
    try:
        return math.isfinite(value)
    except OverflowError:
        return False


def unique(items):
    result = dict(items)
    require(len(items) == len(result), '[JSON_DUPLICATE] Повтор поля JSON')
    return result


def finite(token):
    value = float(token)
    require(number(value), '[JSON_NUMBER] Недопустимое число JSON')
    return value


def integer(token):
    value = int(token)
    require(number(value), '[JSON_NUMBER] Целое вне диапазона измерений')
    return value


def read_json(raw):
    """All control cards use UTF-8, optional BOM and unambiguous fields."""
    try:
        text = raw.removeprefix('\ufeff') if isinstance(raw, str) else raw.decode('utf-8-sig')
        return json.loads(text, object_pairs_hook=unique, parse_int=integer,
                          parse_float=finite, parse_constant=finite)
    except Unverified:
        raise
    except (ValueError, RecursionError) as exc:
        raise Unverified('[JSON_SYNTAX] Неверный формат JSON') from exc


# Preserve the original precision of the three data sources. These are
# dimensionless rotation residuals, not additional manufacturing allowances.
def rigid_rows(matrix, *, source):
    require(isinstance(matrix, list) and len(matrix) == 4,
            '[MATRIX_SIZE] Ожидается матрица 4×4')
    for i, row in enumerate(matrix, 1):
        require(isinstance(row, list) and len(row) == 4,
                f'[MATRIX_SIZE] Ожидаются 4 числа в строке {i}')
        for j, value in enumerate(row, 1):
            require(number(value), f'[MATRIX_NUMBER] Элемент матрицы [{i},{j}] должен быть числом')
    require(matrix[3] == [0, 0, 0, 1], '[MATRIX_FRAME] Неверная последняя строка')
    rows = [row[:3] for row in matrix[:3]]
    require(all(abs(x) <= 2 for row in rows for x in row),
            '[MATRIX_RIGID] Коэффициент поворота вне диапазона')
    a, b, c = rows
    cross = [a[1]*b[2]-a[2]*b[1], a[2]*b[0]-a[0]*b[2], a[0]*b[1]-a[1]*b[0]]
    det = sum(x*y for x,y in zip(cross,c))
    def error(vectors):
        return max(abs(sum(x*y for x,y in zip(r,s)) - (i == j))
                   for i,r in enumerate(vectors) for j,s in enumerate(vectors))
    if source == 'datum':
        valid = math.dist(cross, c) < 1e-10 and error(rows) < 1e-10
    elif source == 'toolpath':
        valid = abs(det-1) < 1e-8 and error(rows) < 1e-8
    elif source == 'product':
        valid = det > 0 and error(list(zip(*rows))) <= 1e-7
    else:
        raise ValueError('Unknown frame source')
    require(valid, '[MATRIX_RIGID] Нужен поворот и перенос без отражения, масштаба или сдвига осей')
    return rows


MESH_ORIENTATION = '[MESH_ORIENTATION] Нарушена ориентация граней сетки'
MESH_OPEN = '[MESH_OPEN] Незамкнутая или немногообразная сетка'
MESH_DEGENERATE = '[MESH_DEGENERATE] Вырожденная грань'


def mesh_issue(mesh):
    errors = mesh['errors']
    if errors['degenerate']:
        return MESH_DEGENERATE
    if errors['boundary_edges'] or errors['nonmanifold_edges']:
        return MESH_OPEN
    if errors['reversed_edges'] or mesh['signed_volume_mm3'] <= 0:
        return MESH_ORIENTATION
    if errors['wrong_normals']:
        return '[MESH_NORMAL] Нормали STL противоречат порядку вершин'
    return mesh.get('limit', '[MESH_INVALID] Нарушена целостность или число оболочек')
