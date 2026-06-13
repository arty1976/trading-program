import pytest
from unittest.mock import patch
from backend.utils import decorators
from backend.utils import retry as retry_module

# Robust import for retry
retry = getattr(decorators, 'retry', None)
if retry is None:
    retry = getattr(retry_module, 'retry', getattr(retry_module, 'retry_sync', None))

@pytest.mark.skipif(retry is None, reason="retry not found")
@patch('time.sleep', return_value=None)
def test_retry_success_first_attempt(mock_sleep):
    call_count = 0
    
    @retry(max_retries=3, delay=1.0, backoff=2.0, exceptions=(Exception,))
    def succeed():
        nonlocal call_count
        call_count += 1
        return "ok"
        
    assert succeed() == "ok"
    assert call_count == 1
    mock_sleep.assert_not_called()

@pytest.mark.skipif(retry is None, reason="retry not found")
@patch('time.sleep', return_value=None)
def test_retry_eventual_success_with_defaults(mock_sleep):
    call_count = 0
    
    @retry(max_retries=3, delay=1.0, backoff=2.0, exceptions=(Exception,))
    def fail_then_succeed():
        nonlocal call_count
        call_count += 1
        if call_count < 3:
            raise ValueError("fail")
        return "ok"
        
    assert fail_then_succeed() == "ok"
    assert call_count == 3
    mock_sleep.assert_any_call(1.0)
    mock_sleep.assert_any_call(2.0)

@pytest.mark.skipif(retry is None, reason="retry not found")
@patch('time.sleep', return_value=None)
def test_retry_exhausted_raises_original_exception(mock_sleep):
    call_count = 0
    
    @retry(max_retries=2, delay=1.0, backoff=2.0, exceptions=(ValueError,))
    def always_fail():
        nonlocal call_count
        call_count += 1
        raise ValueError("always fail")
        
    with pytest.raises(ValueError, match="always fail"):
        always_fail()
        
    assert call_count == 3  # 1 initial + 2 retries

@pytest.mark.skipif(retry is None, reason="retry not found")
@patch('time.sleep', return_value=None)
def test_retry_ignores_unlisted_exceptions(mock_sleep):
    @retry(max_retries=3, delay=1.0, backoff=2.0, exceptions=(ValueError,))
    def raise_type_error():
        raise TypeError("wrong type")
        
    with pytest.raises(TypeError):
        raise_type_error()
        
    mock_sleep.assert_not_called()
