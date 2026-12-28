import importlib.util
import pathlib
import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import patch

spec = importlib.util.spec_from_file_location('line_gate', pathlib.Path(__file__).with_name('__init__.py'))
gate = importlib.util.module_from_spec(spec)
spec.loader.exec_module(gate)

class ImageGateTest(unittest.TestCase):
    def setUp(self):
        gate._pending_images.clear()
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.image = pathlib.Path(self.tmp.name) / 'img.jpg'
        self.image.write_bytes(b'image')
        self.gateway = SimpleNamespace(_is_user_authorized_for_source=lambda source: source.user_id == 'u1')
    def event(self, text, msg_type='text', user='u1', chat='c1', media=False):
        source = SimpleNamespace(platform='line', chat_type='group', user_id=user, chat_id=chat)
        raw = {'source': {'userId': user}, 'message': {'type': msg_type}}
        return SimpleNamespace(source=source, text=text, raw_message=raw, media_urls=[str(self.image)] if media else [], media_types=['image/jpeg'] if media else [])
    def call(self, event):
        with patch.object(gate, '_log_group_message'):
            return gate.gate(event, gateway=self.gateway)
    def test_image_then_request(self):
        self.assertEqual(self.call(self.event('[image]', 'image', media=True))['action'], 'skip')
        req = self.event('小鳥，幫我看剛剛的圖')
        self.assertEqual(self.call(req)['action'], 'rewrite')
        self.assertEqual(req.media_urls, [str(self.image)])
        self.assertEqual(req.media_types, ['image/jpeg'])
    def test_sender_group_and_no_unrelated_trigger(self):
        self.call(self.event('[image]', 'image', media=True))
        for req in (self.event('小鳥看圖', user='u2'), self.event('小鳥看圖', chat='c2'), self.event('小鳥你好')):
            self.call(req)
            self.assertEqual(req.media_urls, [])
        req = self.event('小鳥看圖')
        self.call(req)
        self.assertTrue(req.media_urls)
    def test_expiry_and_missing_identity_and_unauthorized(self):
        with patch.object(gate.time, 'monotonic', return_value=0):
            self.call(self.event('[image]', 'image', media=True))
        with patch.object(gate.time, 'monotonic', return_value=gate.IMAGE_TTL_SECONDS + 1):
            req = self.event('小鳥看圖')
            self.call(req)
            self.assertFalse(req.media_urls)
        self.call(self.event('[image]', 'image', user='u2', media=True))
        e = self.event('[image]', 'image', media=True)
        e.raw_message['source'].pop('userId')
        self.call(e)
        self.assertFalse(gate._pending_images)
    def test_missing_image_and_existing_approval(self):
        self.call(self.event('[image]', 'image', media=True))
        self.image.unlink()
        req = self.event('小鳥看圖')
        self.call(req)
        self.assertFalse(req.media_urls)
        self.assertIsNone(self.call(self.event('/approve')))

class GatewayIntegrationTest(unittest.IsolatedAsyncioTestCase):
    async def test_gateway_rewrite_preserves_media(self):
        from gateway.platforms.event import MessageEvent
        from gateway.run_inbound_hooks import GatewayInboundHooksMixin

        import hermes_cli.lifecycle as lifecycle

        gate._pending_images.clear()
        with tempfile.TemporaryDirectory() as folder:
            image = pathlib.Path(folder) / 'img.jpg'
            image.write_bytes(b'image')
            source = SimpleNamespace(platform=SimpleNamespace(value='line'), chat_type='group', user_id='u1', chat_id='c1')
            runner = GatewayInboundHooksMixin()
            runner._is_user_authorized_for_source = lambda s: True
            async def invoke(name, **kwargs):
                with patch.object(gate, '_log_group_message'):
                    return [gate.gate(**kwargs)]
            raw_image = {'source': {'userId': 'u1'}, 'message': {'type': 'image'}}
            raw_text = {'source': {'userId': 'u1'}, 'message': {'type': 'text'}}
            with patch.object(lifecycle, 'ainvoke_hook', invoke):
                result = await runner._hm_pre_gateway_dispatch_hook(
                    MessageEvent(text='[image]', source=source, raw_message=raw_image,
                                 media_urls=[str(image)], media_types=['image/jpeg']), source)
                self.assertIsNone(result)
                result = await runner._hm_pre_gateway_dispatch_hook(
                    MessageEvent(text='小鳥幫我看圖', source=source, raw_message=raw_text), source)
                self.assertEqual(result.text, '幫我看圖')
                self.assertEqual(result.media_urls, [str(image)])
                self.assertEqual(result.media_types, ['image/jpeg'])

if __name__ == '__main__':
    unittest.main()
