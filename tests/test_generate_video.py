import random
import sys
import tempfile
import unittest
from pathlib import Path

from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))

from generate_gallery_video import build_timeline, photos_from_folder, replacement_slots  # noqa: E402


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

        appearances = {
            photo['id']: [index for index, state in enumerate(states) if photo in state['photos']]
            for photo in [*landscape, *portrait]
        }
        for indexes in appearances.values():
            self.assertEqual(indexes, list(range(indexes[0], indexes[-1] + 1)))

    def test_replacement_slots_are_balanced_in_random_cycles(self):
        slots = list(replacement_slots(8, 3, random.Random(42)))

        self.assertCountEqual(slots[:3], [0, 1, 2])
        self.assertCountEqual(slots[3:6], [0, 1, 2])
        self.assertEqual(len(slots), 8)

    def test_reads_images_from_one_folder_and_detects_orientation(self):
        with tempfile.TemporaryDirectory() as temporary:
            folder = Path(temporary)
            Image.new('RGB', (900, 600)).save(folder / 'horizontal.jpg')
            Image.new('RGB', (600, 900)).save(folder / 'vertical.png')
            (folder / 'ignore.txt').write_text('not a photo')

            photos = photos_from_folder(folder)

        self.assertEqual([photo['id'] for photo in photos], ['horizontal', 'vertical'])
        self.assertEqual([(photo['thumbWidth'], photo['thumbHeight']) for photo in photos], [(900, 600), (600, 900)])


if __name__ == '__main__':
    unittest.main()
