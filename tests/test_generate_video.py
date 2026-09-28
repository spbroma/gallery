import random
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))

from generate_gallery_video import build_timeline, replacement_slots  # noqa: E402


class GalleryVideoTest(unittest.TestCase):
    def test_timeline_uses_three_horizontal_or_vertical_plus_horizontal(self):
        landscape = [
            {'id': f'h{index}', 'thumbWidth': 900, 'thumbHeight': 600}
            for index in range(8)
        ]
        portrait = [
            {'id': f'v{index}', 'thumbWidth': 600, 'thumbHeight': 900}
            for index in range(2)
        ]

        states = build_timeline([*landscape, *portrait], random.Random(42))

        for state in states:
            if state['layout'] == 'landscape':
                self.assertEqual(len(state['photos']), 3)
                self.assertTrue(all(photo['thumbWidth'] > photo['thumbHeight'] for photo in state['photos']))
            else:
                self.assertEqual(len(state['photos']), 2)
                self.assertGreater(state['photos'][0]['thumbHeight'], state['photos'][0]['thumbWidth'])
                self.assertGreater(state['photos'][1]['thumbWidth'], state['photos'][1]['thumbHeight'])

        shown = {photo['id'] for state in states for photo in state['photos']}
        self.assertEqual(shown, {photo['id'] for photo in [*landscape, *portrait]})
        self.assertEqual(len(states), 8)

    def test_replacement_slots_are_balanced_in_random_cycles(self):
        slots = list(replacement_slots(8, 3, random.Random(42)))

        self.assertCountEqual(slots[:3], [0, 1, 2])
        self.assertCountEqual(slots[3:6], [0, 1, 2])
        self.assertEqual(len(slots), 8)


if __name__ == '__main__':
    unittest.main()
