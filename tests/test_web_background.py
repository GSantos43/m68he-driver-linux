import unittest
import os
import tempfile
from unittest.mock import patch

from PIL import Image
from m68he.mural import MediaFrameSource
from m68he.web_background import (
    default_welcome_scene,
    read_welcome_scene,
    save_welcome_scene,
    scene_html,
)


class WebBackgroundTests(unittest.TestCase):
    def test_web_source_uses_provider_and_can_switch_back(self):
        source = MediaFrameSource()
        frame = Image.new('RGB', (2, 2), 'red')
        source.set_screen_provider(lambda: frame)
        source.load_web()
        self.assertEqual(source.kind, 'web')
        self.assertIs(source.current_frame(), frame)
        source.load_preset('aurora')
        self.assertEqual(source.kind, 'preset')
        self.assertIsNot(source.current_frame(), frame)

    def test_scene_formats_and_validation(self):
        self.assertIn('console.log(1)', scene_html('javascript', 'console.log(1)'))
        self.assertIn('https://prod.spline.design/a/scene.splinecode', scene_html('spline', 'https://prod.spline.design/a/scene.splinecode'))
        self.assertIn('data-us-project="abc123"', scene_html('unicorn', 'abc123'))
        for kind, value in [('spline', 'file:///tmp/x'), ('unicorn', 'x" onload="bad'), ('html', '')]:
            with self.subTest(kind=kind), self.assertRaises(ValueError):
                scene_html(kind, value)

    def test_customized_unicorn_scene_hides_only_its_own_layers(self):
        specific = scene_html('unicorn', 's8IaFsZJ8csCB32NiIvD')
        other = scene_html('unicorn', 'another_scene')
        self.assertIn("['text','text1','grain']", specific)
        self.assertNotIn("['text','text1','grain']", other)

    def test_wave_mesh_is_packaged_and_requires_no_remote_code(self):
        document = scene_html('wave', 'night')
        self.assertIn("window.addEventListener('pointerdown'", document)
        self.assertIn('prefers-reduced-motion', document)
        self.assertNotIn('https://', document)
        with self.assertRaises(ValueError):
            scene_html('wave', 'unknown')

    def test_wave_mesh_is_the_fresh_installation_default(self):
        scene = default_welcome_scene()
        self.assertEqual(scene, {'kind': 'wave', 'value': 'night', 'base': ''})
        self.assertIn('pointerdown', scene_html(scene['kind'], scene['value']))

    @unittest.skipIf(os.name == 'nt', 'uses the XDG config directory')
    def test_welcome_scene_persists_in_user_config(self):
        with tempfile.TemporaryDirectory() as directory, patch.dict(os.environ, {'XDG_CONFIG_HOME': directory}):
            self.assertIsNone(read_welcome_scene())
            save_welcome_scene('unicorn', 's8IaFsZJ8csCB32NiIvD')
            self.assertEqual(read_welcome_scene()['value'], 's8IaFsZJ8csCB32NiIvD')


if __name__ == '__main__':
    unittest.main()
