import contextlib
import io
import unittest
from types import SimpleNamespace
from access_log import AccessLogMixin

class AccessLogTest(unittest.TestCase):
    def test_privacy_and_filtering(self):
        handler=AccessLogMixin()
        handler.client_address=('127.0.0.1',1234)
        handler.server=SimpleNamespace()
        stream=io.StringIO()
        with contextlib.redirect_stdout(stream):
            for method,path,status in [
                ('POST','/auth/login?token=secret-key',303),
                ('GET','/sync/session',200),
                ('GET','/sync?client=secret-client',200),
                ('GET','/render?id=secret-pdf',200),
                ('POST','/sync',200),
                ('GET','/sync',401),('GET','/sync',401),
                ('POST','/auth/login',401),
                ('GET','/secret-note-content',404),
            ]:
                handler.command=method;handler.path=path
                handler.log_request(status)
            handler.log_message('malformed secret-key')
        result=stream.getvalue()
        self.assertIn('로그인 성공',result)
        self.assertIn('접속 인증 성공',result)
        self.assertIn('POST /sync 200',result)
        self.assertIn('로그인 실패',result)
        self.assertEqual(result.count('GET /sync 401'),1)
        self.assertNotIn('GET /sync 200',result)
        self.assertNotIn('/render',result)
        self.assertNotIn('secret-',result)
        self.assertIn('[other] 404',result)
