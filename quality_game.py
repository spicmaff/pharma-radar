"""Conditional zero-sum stress test of five commercial routes. Standard library only."""
from itertools import combinations
from math import isfinite
from json import dumps

STRATEGIES = ('Импорт', 'Локализация', 'Контракт', 'Разработка', 'Отказ')
RESPONSES = ('Без изменений', 'Снижение цены', 'Ранний запуск')
# Fictional relative utility, deliberately no link to actual commercial values.
EXAMPLE = ((7, -3, 3), (9, 4, -4), (6, 1, 1), (13, -2, 7), (0, 0, 0))
NOTE = ('Условные баллы относительно отказа. Чем выше, тем лучше. Столбцы описывают '
        'внешние сценарии. Для стресс-теста соперник минимизирует наш результат. '
        'Веса равновесия не оценивают вероятность действий конкурента. '
        'Смешанная стратегия применима к повторяемым решениям без наблюдения выбора соперником. '
        'Для единственного необратимого решения сравнивайте чистые стратегии. '
        'Расчёт не подтверждает права, выполнимость или коммерческий допуск.')
EPS = 1e-9


def _number(x):
    if type(x) not in (float, int) or not -1e12 <= x <= 1e12 or not isfinite(x):
        raise ValueError('Нужно конечное число в диапазоне ±10¹².')
    return float(x)


def _matrix(raw):
    if not isinstance(raw, (list, tuple)) or len(raw) != 5 or any(
        not isinstance(r, (list, tuple)) or len(r) != 3 for r in raw
    ):
        raise ValueError('Укажите пять строк стратегий и три столбца ответов.')
    return [[_number(v) for v in row] for row in raw]


def _linear(a, b):
    """Gauss-Jordan with pivoting. Skip singular active sets."""
    n = len(b)
    rows = [list(r) + [v] for r, v in zip(a, b)]
    for j in range(n):
        pivot = max(range(j, n), key=lambda i: abs(rows[i][j]))
        rows[j], rows[pivot] = rows[pivot], rows[j]
        scale = rows[j][j]
        if abs(scale) <= 1e-13:
            return None
        rows[j] = [v / scale for v in rows[j]]
        for i in range(n):
            if i != j:
                rows[i] = [x - rows[i][j]*y for x, y in zip(rows[i], rows[j])]
    return [row[-1] for row in rows]


def _max_security(a):
    # At a vertex with k positive probabilities, k independent payoff
    # inequalities are tight (after eliminating zero-probability rows).
    n, m = len(a), len(a[0])
    best = float('-inf')
    for k in range(1, min(n, m)+1):
        for support in combinations(range(n), k):
            for active in combinations(range(m), k):
                lhs = [[1.]*k + [0.]] + [[a[i][j] for i in support] + [-1.] for j in active]
                x = _linear(lhs, [1.] + [0.]*k)
                if x is None or min(x[:-1]) < -EPS:
                    continue
                weights = [0.]*n
                for i, w in zip(support, x):
                    weights[i] = max(0.,w)
                norm = sum(weights)
                if norm <= 0:
                    continue
                weights = [w/norm for w in weights]
                value = min(sum(w*r[j] for w, r in zip(weights, a)) for j in range(m))
                if value > best + 1e-13:
                    best, strategy = value, weights
    return best, strategy


def _equilibrium(a):
    lo, hi = min(map(min,a)), max(map(max,a))
    scale = hi-lo or 1.
    normalized = [[(x-lo)/scale for x in row] for row in a]
    v, p = _max_security(normalized)
    neg, q = _max_security([[-x for x in col] for col in zip(*normalized)])
    if abs(v+neg) > 1e-8:
        raise ArithmeticError('Слишком большой разрыв прямой и двойственной задач.')
    lower = min(sum(w*x for w,x in zip(p,col)) for col in zip(*a))
    upper = max(sum(w*x for w,x in zip(q,row)) for row in a)
    return dict(player=p, opponent=q, value=(lower+upper)/2, lower=lower,
                upper=upper, gap=abs(upper-lower))


def _pure(a):
    benchmarks = list(map(max,zip(*a)))
    rows = []
    for name,row in zip(STRATEGIES,a):
        regrets = [b-x for b,x in zip(benchmarks,row)]
        rows.append(dict(strategy=name,worst=min(row),max_regret=max(regrets),regrets=regrets))
    best_regret = min(r['max_regret'] for r in rows)
    best_worst = max(r['worst'] for r in rows)
    mm = [r['strategy'] for r in rows if abs(r['max_regret']-best_regret) <= EPS]
    mx = [r['strategy'] for r in rows if abs(r['worst']-best_worst) <= EPS]
    return dict(rows=rows,minimax=mm,maximin=mx,best_regret=best_regret,
                guaranteed=best_worst,column_best=benchmarks)


def analyze(payoffs=None, delta=1.0):
    """Replace the entire matrix with user-specified 5×3 utility scores.
    Delta independently perturbs one cell at a time, including the outside option.
    """
    a = _matrix(EXAMPLE if payoffs is None else payoffs)
    delta = _number(delta)
    if delta < 0:
        raise ValueError('Шаг чувствительности должен быть неотрицательным.')
    result = _pure(a)
    sensitivity = []
    for i, name in enumerate(STRATEGIES):
        for j, response in enumerate(RESPONSES):
            for change in (-delta,delta) if delta else ():
                perturbed = [row[:] for row in a]
                perturbed[i][j] += change
                x = _pure(perturbed)
                sensitivity.append(dict(strategy=name,response=response,change=change,
                    minimax=x['minimax'],maximin=x['maximin'],best_regret=x['best_regret'],
                    changed=x['minimax']!=result['minimax']))
    return dict(strategies=list(STRATEGIES),responses=list(RESPONSES),payoffs=a,
                illustrative=True, source='example' if payoffs is None else 'user',
                assumption=('Вымышленный пример. ' if payoffs is None else 'Введённые пользователем оценки. ')+NOTE,
                unit='условные баллы', approval=False, equilibrium=_equilibrium(a), delta=delta,
                sensitivity=sensitivity, changes=sum(t['changed'] for t in sensitivity), **result)


if __name__ == '__main__':
    print(dumps(analyze(),ensure_ascii=False,allow_nan=False))
