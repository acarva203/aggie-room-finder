import unittest
from datetime import date
from server import parse
day=date(2027,1,6)
def sample(name='1060 BAINER',length=76):
    header='January 6, 2027 5<br>&nbsp;am<tr class="dataRows"><a href="#">'+name+'</a>'
    return header+''.join(f'<td class="space-{color}" data-index="{i}"></td>' for i,color in enumerate((['white','gold','red','unknown']*19)[:length],1))
class ScheduleTests(unittest.TestCase):
    def test_only_white_is_free(self):
        self.assertEqual(parse(sample(),day)['1060'],'1000'*19)
    def test_aliases(self):
        for name,num in [('ROCK HALL','194'),('CALIFORNIA HALL','1100'),('2000E TLC','2000E')]:
            self.assertIn(num,parse(sample(name),day))
    def test_fail_closed(self):
        with self.assertRaises(ValueError): parse(sample(length=75),day)
        with self.assertRaises(ValueError): parse(sample(),date(2027,1,7))
        self.assertIsNone(parse(sample()+sample(),day)['1060'])
