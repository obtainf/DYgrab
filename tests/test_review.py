"""Check report generation with invented transcripts and edits."""
import copy
import unittest

import _support
import review


class ReviewTests(unittest.TestCase):
    def setUp(self):
        self.vid = '9' * 19
        self.author = {'author': '样稿', 'handle': 'demo'}
        self.row = {
            'id': self.vid,
            'segments': [
                {'t': 1.01, 'end': 2, 'text': '今天有10人到场。'},
                {'t': 22, 'end': 27, 'text': '周日不开放。'},
                {'t': 47.01, 'end': 49, 'text': '出发时刻。'},
                {'t': 48, 'end': 50, 'text': '会议时间。'},
                {'t': 50, 'end': 53.31, 'text': '另外还有 22 条。'},
            ],
            'flags': [],
            'duration': 78.0,
        }
        self.names = {self.vid: '单篇文案/测试 标题.md'}
        self.rows = {self.vid: self.row}
        self.history_id = '8' * 19

    def add_history(self, *pairs):
        self.rows[self.history_id] = {
            'id': self.history_id,
            'segments': [{'t': 1.01, 'end': 2, 'text': '之前核对过这段话。'}],
            'duration': 3,
            'flags': [],
            'subtitle_checks': [
                dict(segment_start=1.01, t=1.88, before=before, after=after)
                for before, after in pairs
            ],
        }

    def test_timeline(self):
        self.assertEqual(list(review.timeline(self.row)), [
            ('段间空白', 27., 47.01),
            ('时间重叠', 48., 49.),
            ('尾部空白', 53.31, 78.),
        ])

    def test_safe_non_mutation_and_evidence(self):
        self.add_history(('今天有10人到场', '今天有11人到场'),
                         ('周日不开放', '周日开放'),
                         ('出发时刻', '出发时间'),
                         ('会议时间', '会议时段'))
        before = copy.deepcopy(self.rows)
        evidence = {self.vid: dict(t=1.5, caption='字幕 11', reason='需要听核 | [内容] <img>')}
        result = review.render(self.author, self.rows, self.names, evidence)
        self.assertEqual(set(result), {'复核清单.md', '校订索引.md'})
        report = result['复核清单.md']
        for value in ('**1** 处数字', '**1** 处否定词', '出发时刻', '会议时间', '00:01.01',
                      '00:01.50', '字幕 11', r'\| \[内容\] &lt;img&gt;', '另外还有 22 条。', '%20'):
            self.assertIn(value, report)
        self.assertEqual(before, self.rows)

    def test_author_scope(self):
        self.add_history(('周日不开放', '周日开放'))
        review.render(self.author, self.rows, self.names)
        other = dict(self.author, handle='different', homepage='https://www.douyin.com/user/fixture')
        qa = review.render(other, {self.vid: self.row}, self.names)['复核清单.md']
        self.assertIn('**0** 处数字、**0** 处否定词，再看 0 处用词', qa)

    def test_author_history_suggests_never_applies(self):
        self.add_history(('今天有10人到场', '今天有11人到场'))
        qa = review.render(self.author, self.rows, self.names)
        reversed_rows = dict(reversed(list(self.rows.items())))
        self.assertEqual(qa, review.render(self.author, reversed_rows, self.names))
        self.assertIn('**1** 处数字', qa['复核清单.md'])
        self.assertIn(f'机器原稿/{self.history_id}.json', qa['校订索引.md'])
        self.assertIn('00:01.88', qa['校订索引.md'])
        self.assertIn('已抽查字幕 1 篇', qa['校订索引.md'])
        self.assertEqual(self.row['segments'][0]['text'], '今天有10人到场。')

    def test_deterministic_grouping(self):
        self.row['segments'][-1]['text'] = '这段文字作为足够长的片尾测试样本分组不应该表示音频相同'
        other = copy.deepcopy(self.row)
        other['id'] = self.history_id
        other['segments'][-1]['text'] += '。'
        self.rows[other['id']] = other
        qa = review.render(self.author, self.rows, self.names)['复核清单.md']
        self.assertIn('### 2 篇', qa)


if __name__ == '__main__':
    unittest.main()
