import collections
import io
import json
import os

from tabulate import tabulate


# The row the 'Relative (latency)' column is divided by: serpyco-rs on that path and format. Every
# other library follows, fastest first.
BASELINES = ('serpyco_rs', 'serpyco_rs_codec', 'serpyco_rs_codec_msgpack')


def tables(res):
    """Split each group by format, so JSON and MessagePack rows each get their own baseline."""
    for group, val in sorted(res.items(), reverse=True):
        msgpack = {lib: r for lib, r in val.items() if 'msgpack' in lib}
        other = {lib: r for lib, r in val.items() if lib not in msgpack}
        for title, rows in ((group, other), (f'{group} (MessagePack)', msgpack)):
            if rows:
                yield title, rows


def order(rows):
    """The serpyco-rs row, if the group has one, then the rest fastest first."""
    baseline = next((lib for lib in BASELINES if lib in rows), None)
    rest = sorted((lib for lib in rows if lib != baseline), key=lambda lib: rows[lib]['median'])
    return baseline, ([baseline] if baseline else []) + rest


def aggregate(storage='.benchmarks'):
    benchmarks_dir = os.path.join(storage, os.listdir(storage)[0])
    res = collections.defaultdict(dict)
    for filename in os.listdir(benchmarks_dir):
        with open(os.path.join(benchmarks_dir, filename)) as fileh:
            data = json.loads(fileh.read())

        for each in data['benchmarks']:
            res[each['group']][each['extra_info']['lib']] = {
                'data': [val * 1_000_000 for val in each['stats']['data']],
                'median': each['stats']['median'] * 1_000_000,
                'ops': each['stats']['ops'],
                'correct': each['extra_info']['correct'],
            }
    return res


def tab(obj):
    buf = io.StringIO()
    headers = (
        'Library',
        'Median latency (microseconds)',
        'Operations per second',
        'Relative (latency)',
    )
    for title, val in tables(obj):
        buf.write('\n' + '#### ' + title + '\n\n')
        baseline, libs = order(val)
        # Relative cells stay blank without a correct, nonzero serpyco-rs row to divide by.
        base = val[baseline]['median'] if baseline and val[baseline]['correct'] else None
        table = []
        for lib in libs:
            correct = val[lib]['correct']
            table.append(
                [
                    lib,
                    val[lib]['median'] if correct else None,
                    '%.1f' % val[lib]['ops'] if correct else None,
                    0,
                ]
            )
        for each in table:
            each[3] = '%.2f' % (each[1] / base) if base and isinstance(each[1], float) else None
            each[1] = '%.1f' % each[1] if isinstance(each[1], float) else None
        buf.write(tabulate(table, headers, tablefmt='github') + '\n')

    return buf.getvalue()


if __name__ == '__main__':
    print(tab(aggregate()))
