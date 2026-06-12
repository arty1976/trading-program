import logging
import re

class SensitiveDataFilter(logging.Filter):
    def __init__(self):
        super().__init__()
        self.patterns = [
            (re.compile(r'\d{8}-\d{2}'), '********-**'),  # Account number
            (re.compile(r'(appkey|app_key|secret|appsecret|token|access_token|password|apikey|api_key)["\']?\s*[:=]\s*["\']?([a-zA-Z0-9_\-\.]+)["\']?', re.IGNORECASE), r'\1="********"'),
            (re.compile(r'Bearer\s+[a-zA-Z0-9_\-\.]+', re.IGNORECASE), 'Bearer ********'),
        ]

    def _mask(self, msg: str) -> str:
        for pattern, repl in self.patterns:
            msg = pattern.sub(repl, msg)
        return msg

    def filter(self, record: logging.LogRecord) -> bool:
        if isinstance(record.msg, str):
            record.msg = self._mask(record.msg)
        
        if record.args:
            if isinstance(record.args, dict):
                for k, v in record.args.items():
                    if isinstance(v, str):
                        record.args[k] = self._mask(v)
            elif isinstance(record.args, tuple):
                new_args = []
                for arg in record.args:
                    if isinstance(arg, str):
                        arg = self._mask(arg)
                    new_args.append(arg)
                record.args = tuple(new_args)
        return True
