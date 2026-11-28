"""验收运行与分档单的 CSV 导出。

分档单（items）在下载时一并带上该条目所在档的验收结果，满足“分档单下载带上
验收结果”。另提供逐档验收表与逐套分组明细表，供复核与追溯。
"""

from fastapi import HTTPException

from src.constants.workflow import Decision
from src.domain.spec import COARSE, GRADES, MEDIUM, FINE
from src.services.acceptance import get_run

_GRADE_LABELS = {FINE: '细档', MEDIUM: '中档', COARSE: '粗档'}
_STATUS_LABELS = {'pass': '准领', 'stop': '停领', 'not_gradable': '换不出'}


def _require_approved(review):
    if review is None or review.decision != Decision.APPROVED:
        raise HTTPException(409, '验收复核通过后可下载正式 CSV')


def _items_table(result):
    rows = []
    for item in result['items']:
        grade = item['converted_grade']
        rows.append({
            'sample_id': item['sample_id'],
            'group': item['group'],
            'test_d50_um': item['test_d50_um'],
            'empirical_percentile': item['empirical_percentile'],
            'aligned_d50_um': item['aligned_d50_um'],
            'raw_grade': item['raw_grade'],
            'converted_grade': grade or '',
            'acceptance': item['acceptance'],
        })
    return {
        'key': 'items',
        'columns': ['sample_id', 'group', 'test_d50_um', 'empirical_percentile',
                    'aligned_d50_um', 'raw_grade', 'converted_grade', 'acceptance'],
        'rows': rows,
    }


def _grades_table(result):
    rows = []
    for grade in GRADES:
        entry = result['acceptance'][grade]
        rows.append({
            'grade': grade,
            'grade_label': _GRADE_LABELS[grade],
            'status': entry['status'],
            'status_label': _STATUS_LABELS.get(entry['status'], entry['status']),
            **{f'set_{key}': value for key, value in entry['sets'].items()},
        })
    columns = ['grade', 'grade_label', 'status', 'status_label'] + [
        column for column in dict.fromkeys(
            column for row in rows for column in row) if column.startswith('set_')]
    return {'key': 'grades', 'columns': columns, 'rows': rows}


def _set_groups_table(result):
    rows = []
    for entry in result['sets']:
        for group in entry['groups']:
            for grade in GRADES:
                stats = group['grades'][grade]
                rows.append({
                    'set_key': entry['key'],
                    'group': group['group'],
                    'grade': grade,
                    'fixed_pairs': group['fixed_pairs'],
                    'pool_test': group['pool_test'],
                    'pool_reference': group['pool_reference'],
                    'pairable': group['pairable'],
                    'truth_count': stats['truth_count'],
                    'worst_raw_errors': stats['worst_raw_errors'],
                    'worst_conv_errors': stats['worst_conv_errors'],
                    'max_diff': stats['max_diff'],
                    'passed': stats['passed'],
                    'reason': stats['reason'],
                })
    return {
        'key': 'set_groups',
        'columns': ['set_key', 'group', 'grade', 'fixed_pairs', 'pool_test', 'pool_reference',
                    'pairable', 'truth_count', 'worst_raw_errors', 'worst_conv_errors',
                    'max_diff', 'passed', 'reason'],
        'rows': rows,
    }


def acceptance_csv(session, run_id, key, actor):
    run, review = get_run(session, run_id, actor)
    _require_approved(review)
    builders = {'items': _items_table, 'grades': _grades_table, 'set_groups': _set_groups_table}
    if key not in builders:
        raise LookupError('找不到结果表')
    return builders[key](run.result)
