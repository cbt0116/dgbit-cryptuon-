"""Environment selection tests: no keys, exchange connections or orders."""

import asyncio
import importlib
from unittest.mock import AsyncMock, Mock

import pytest
from pybit.unified_trading import HTTP, WebSocket
from pydantic import ValidationError

from dgbit_api.core.config import Settings
from dgbit_core.config import BybitEnvironment
from dgbit_core.data.data_fetcher import BybitDataFetcher
from dgbit_core.data.fetcher import (
    BybitDataFetcher as CompatFetcher,
)
from dgbit_core.data.fetcher import BybitDataSource, DataFetcher
from dgbit_data.adapters.bybit import BybitAdapter
from dgbit_data.adapters.factory import AdapterFactory, create_adapter
from dgbit_services.execution import BybitAdapter as ExecutionAdapter
from dgbit_services.execution import ExecutionConfig


@pytest.fixture(autouse=True)
def isolated_testnet_settings(monkeypatch):
    monkeypatch.setitem(BybitEnvironment.model_config, 'env_file', None)
    monkeypatch.setitem(Settings.model_config, 'env_file', None)
    monkeypatch.delenv('BYBIT_TESTNET', raising=False)


@pytest.mark.parametrize('value, expected', [(None, True), ('true', True), ('false', False)])
@pytest.mark.parametrize('client_kind', [
    'fetcher', 'source', 'compat', 'unified', 'adapter', 'factory', 'convenience', 'execution',
])
def test_testnet_setting_reaches_http(monkeypatch, value, expected, client_kind):
    if value is not None:
        monkeypatch.setenv('BYBIT_TESTNET', value)
    assert Settings(_env_file=None).bybit_testnet is expected
    http = Mock(return_value=Mock(spec=HTTP))
    monkeypatch.setattr('pybit.unified_trading.HTTP', http)

    if client_kind == 'fetcher':
        BybitDataFetcher()
    elif client_kind == 'source':
        BybitDataSource()
    elif client_kind == 'compat':
        CompatFetcher()
    elif client_kind == 'unified':
        DataFetcher()
    elif client_kind == 'adapter':
        BybitAdapter()._get_session()
    elif client_kind == 'factory':
        AdapterFactory.create_data_adapter('bybit')._get_session()
    elif client_kind == 'convenience':
        create_adapter('bybit')._get_session()
    else:
        asyncio.run(ExecutionAdapter(ExecutionConfig())._get_client())

    http.assert_called_once()
    assert http.call_args.kwargs['testnet'] is expected


@pytest.mark.parametrize('fetcher_class', [BybitDataFetcher, BybitDataSource, CompatFetcher])
@pytest.mark.parametrize('explicit', [True, False])
def test_testnet_websocket_keeps_explicit_http_environment(monkeypatch, fetcher_class, explicit):
    monkeypatch.setenv('BYBIT_TESTNET', str(not explicit))
    http = Mock(return_value=Mock(spec=HTTP))
    websocket = Mock(return_value=Mock(spec=WebSocket))
    monkeypatch.setattr('pybit.unified_trading.HTTP', http)
    monkeypatch.setattr('pybit.unified_trading.WebSocket', websocket)

    fetcher = fetcher_class(testnet=explicit)
    callback = Mock()
    if fetcher_class is BybitDataFetcher:
        fetcher.stream_klines('BTCUSDT', callback)
    else:
        fetcher.stream_klines('BTCUSDT', '1', callback)

    assert http.call_args.kwargs['testnet'] is explicit
    websocket.assert_called_once_with(testnet=explicit, channel_type='spot')
    websocket.return_value.kline_stream.assert_called_once()


def test_testnet_rejects_invalid_environment(monkeypatch):
    monkeypatch.setenv('BYBIT_TESTNET', 'invalid')
    with pytest.raises(ValidationError):
        BybitDataFetcher()


@pytest.mark.parametrize('value, expected', [(None, True), ('false', False)])
def test_testnet_data_service_passes_config_to_adapter(monkeypatch, value, expected):
    from dgbit_data import service
    from dgbit_data.models import Exchange

    if value is not None:
        monkeypatch.setenv('BYBIT_TESTNET', value)
    monkeypatch.setattr(service, 'CacheManager', Mock())
    instance = service.DataService()
    adapter = instance._get_adapter(Exchange.BYBIT)

    assert adapter.config.testnet is expected
    assert instance._get_adapter(Exchange.BYBIT) is adapter


@pytest.mark.parametrize('service_kind', ['data', 'execution'])
@pytest.mark.parametrize('value', [None, 'false'])
@pytest.mark.parametrize('flag', [None, '--testnet', '--mainnet'])
def test_testnet_service_flags_override_environment(monkeypatch, service_kind, value, flag):
    if value is not None:
        monkeypatch.setenv('BYBIT_TESTNET', value)
    monkeypatch.setattr('sys.argv', ['service', *([flag] if flag else [])])
    expected = flag == '--testnet' if flag else value != 'false'
    if service_kind == 'data':
        from dgbit_data import service as module

        constructor = Mock(return_value=Mock(run=AsyncMock()))
        monkeypatch.setattr(module, 'DataService', constructor)
        monkeypatch.setattr(module, 'logger', Mock())
        module.run_service()
        # DataService resolves an omitted flag when constructed.
        passed = constructor.call_args.kwargs['testnet']
        from dgbit_core.config import resolve_testnet

        assert resolve_testnet(passed) is expected
    else:
        from dgbit_services import execution as module

        constructor = Mock(return_value=Mock(start=AsyncMock()))
        monkeypatch.setattr(module, 'ExecutionService', constructor)
        monkeypatch.setattr(module, 'logger', Mock())
        asyncio.run(module.run_execution_service())
        assert constructor.call_args.kwargs['testnet'] is expected


@pytest.mark.parametrize('value, expected', [(None, True), ('false', False)])
def test_testnet_worker_passes_settings_to_fetcher(monkeypatch, value, expected):
    if value is not None:
        monkeypatch.setenv('BYBIT_TESTNET', value)
    # The removed TradingStrategy alias is a separate entry-point issue (#21).
    # Stub it so this test isolates worker environment forwarding.
    monkeypatch.setattr('dgbit_core.trading.strategy.TradingStrategy', Mock(), raising=False)
    monkeypatch.setattr('dgbit_api.core.logging.setup_logging', Mock())
    worker = importlib.import_module('dgbit_api.workers.backtest_runner')
    monkeypatch.setattr(worker, 'settings', Settings(_env_file=None))
    monkeypatch.setattr(worker, 'init_db', AsyncMock())
    monkeypatch.setattr(worker, 'logger', Mock())
    monkeypatch.setattr(worker, 'NNGWorker', Mock(return_value=Mock(
        start=AsyncMock(side_effect=asyncio.CancelledError),
    )))
    http = Mock(return_value=Mock(spec=HTTP))
    monkeypatch.setattr('pybit.unified_trading.HTTP', http)

    with pytest.raises(asyncio.CancelledError):
        asyncio.run(worker.run_backtest_worker())

    assert http.call_args.kwargs['testnet'] is expected
    worker.logger.info.assert_any_call('Bybit environment: %s', 'testnet' if expected else 'mainnet')


@pytest.mark.parametrize('testnet', [True, False])
def test_testnet_fetcher_logs_active_environment(monkeypatch, testnet):
    logger = Mock()
    monkeypatch.setattr('dgbit_core.data.data_fetcher.logger', logger)
    monkeypatch.setattr('pybit.unified_trading.HTTP', Mock(return_value=Mock(spec=HTTP)))

    BybitDataFetcher(testnet=testnet)

    logger.info.assert_called_once_with(
        'Bybit data environment: {}', 'testnet' if testnet else 'mainnet',
    )
