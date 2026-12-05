# 시험 실행 결과

- 커밋: 84a630487c02805d8d4e8e9705360cf0155a7255
- 커밋 메시지: 시험: 감독이 넣은 키 두 개(METACULUS_TOKEN, ANTHROPIC_API_KEY) 저장 확인 [test]
- 결과: failure
- 걸린 시간(초): -
- 없는 키: 없음

## 로그 끝부분 (최대 150줄)

```
    |     ^^^^^^^
    |   File "/home/runner/work/nunchi-bot/nunchi-bot/.venv/lib/python3.11/site-packages/litellm/litellm_core_utils/exception_mapping_utils.py", line 2477, in exception_type
    |     _map_openai_exception(
    |   File "/home/runner/work/nunchi-bot/nunchi-bot/.venv/lib/python3.11/site-packages/litellm/litellm_core_utils/exception_mapping_utils.py", line 474, in _map_openai_exception
    |     raise InternalServerError(
    | litellm.exceptions.InternalServerError: litellm.InternalServerError: InternalServerError: OpenAIException - Connection error.
    +------------------------------------

During handling of the above exception, another exception occurred:

  + Exception Group Traceback (most recent call last):
  |   File "/opt/hostedtoolcache/Python/3.11.18/x64/lib/python3.11/asyncio/tasks.py", line 277, in __step
  |     result = coro.send(None)
  |              ^^^^^^^^^^^^^^^
  |   File "/home/runner/work/nunchi-bot/nunchi-bot/.venv/lib/python3.11/site-packages/forecasting_tools/forecast_bots/forecast_bot.py", line 347, in _run_individual_question_with_error_propagation
  |     self._reraise_exception_with_prepended_message(e, error_message)
  |   File "/home/runner/work/nunchi-bot/nunchi-bot/.venv/lib/python3.11/site-packages/forecasting_tools/forecast_bots/forecast_bot.py", line 748, in _reraise_exception_with_prepended_message
  |     raise ExceptionGroup(
  | ExceptionGroup: 1 sub-exceptions -> Error while processing question url: 'https://www.metaculus.com/questions/43321': 1 sub-exceptions -> All 1 research reports/predictions failed: Errors: ['InternalServerError: litellm.InternalServerError: InternalServerError: OpenAIException - Connection error.'] (1 sub-exception)
  +-+---------------- 1 ----------------
    | Traceback (most recent call last):
    |   File "/home/runner/work/nunchi-bot/nunchi-bot/.venv/lib/python3.11/site-packages/aiohttp/connector.py", line 1592, in _create_direct_connection
    |     hosts = await self._resolve_host(host, port, traces=traces)
    |             ^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^
    |   File "/home/runner/work/nunchi-bot/nunchi-bot/.venv/lib/python3.11/site-packages/aiohttp/connector.py", line 1202, in _resolve_host
    |     return await asyncio.shield(resolved_host_task)
    |            ^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^
    |   File "/opt/hostedtoolcache/Python/3.11.18/x64/lib/python3.11/asyncio/futures.py", line 287, in __await__
    |     yield self  # This tells Task to wait for completion.
    |     ^^^^^^^^^^
    |   File "/opt/hostedtoolcache/Python/3.11.18/x64/lib/python3.11/asyncio/tasks.py", line 349, in __wakeup
    |     future.result()
    |   File "/opt/hostedtoolcache/Python/3.11.18/x64/lib/python3.11/asyncio/futures.py", line 203, in result
    |     raise self._exception.with_traceback(self._exception_tb)
    |   File "/opt/hostedtoolcache/Python/3.11.18/x64/lib/python3.11/asyncio/tasks.py", line 279, in __step
    |     result = coro.throw(exc)
    |              ^^^^^^^^^^^^^^^
    |   File "/home/runner/work/nunchi-bot/nunchi-bot/.venv/lib/python3.11/site-packages/aiohttp/connector.py", line 1233, in _resolve_host_with_throttle
    |     addrs = await self._resolver.resolve(host, port, family=self._family)
    |             ^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^
    |   File "/home/runner/work/nunchi-bot/nunchi-bot/.venv/lib/python3.11/site-packages/aiohttp/resolver.py", line 47, in resolve
    |     infos = await self._loop.getaddrinfo(
    |             ^^^^^^^^^^^^^^^^^^^^^^^^^^^^^
    |   File "/opt/hostedtoolcache/Python/3.11.18/x64/lib/python3.11/asyncio/base_events.py", line 868, in getaddrinfo
    |     return await self.run_in_executor(
    |            ^^^^^^^^^^^^^^^^^^^^^^^^^^^
    |   File "/opt/hostedtoolcache/Python/3.11.18/x64/lib/python3.11/asyncio/futures.py", line 287, in __await__
    |     yield self  # This tells Task to wait for completion.
    |     ^^^^^^^^^^
    |   File "/opt/hostedtoolcache/Python/3.11.18/x64/lib/python3.11/asyncio/tasks.py", line 349, in __wakeup
    |     future.result()
    |   File "/opt/hostedtoolcache/Python/3.11.18/x64/lib/python3.11/asyncio/futures.py", line 203, in result
    |     raise self._exception.with_traceback(self._exception_tb)
    |   File "/opt/hostedtoolcache/Python/3.11.18/x64/lib/python3.11/concurrent/futures/thread.py", line 58, in run
    |     result = self.fn(*self.args, **self.kwargs)
    |              ^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^
    |   File "/opt/hostedtoolcache/Python/3.11.18/x64/lib/python3.11/socket.py", line 974, in getaddrinfo
    |     for res in _socket.getaddrinfo(host, port, family, type, proto, flags):
    |                ^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^
    | socket.gaierror: [Errno -2] Name or service not known
    | 
    | During handling of the above exception, another exception occurred:
    | 
    | Traceback (most recent call last):
    |   File "/opt/hostedtoolcache/Python/3.11.18/x64/lib/python3.11/asyncio/tasks.py", line 279, in __step
    |     result = coro.throw(exc)
    |              ^^^^^^^^^^^^^^^
    |   File "/home/runner/work/nunchi-bot/nunchi-bot/.venv/lib/python3.11/site-packages/forecasting_tools/forecast_bots/forecast_bot.py", line 466, in _research_and_make_predictions
    |     research = await self.run_research(question)
    |                ^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^
    |   File "/home/runner/work/nunchi-bot/nunchi-bot/main.py", line 140, in run_research
    |     research = await researcher.invoke(prompt)
    |                ^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^
    |   File "/home/runner/work/nunchi-bot/nunchi-bot/.venv/lib/python3.11/site-packages/forecasting_tools/ai_models/general_llm.py", line 261, in invoke
    |     await self._invoke_with_request_cost_time_and_token_limits_and_retry(prompt)
    |   File "/home/runner/work/nunchi-bot/nunchi-bot/.venv/lib/python3.11/site-packages/forecasting_tools/ai_models/model_interfaces/retryable_model.py", line 58, in wrapper_with_access_to_self_variable
    |     return await wrapper_with_action(self, *args, **kwargs)
    |            ^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^
    |   File "/home/runner/work/nunchi-bot/nunchi-bot/.venv/lib/python3.11/site-packages/tenacity/asyncio/__init__.py", line 232, in async_wrapped
    |     return await copy(fn, *args, **kwargs)  # type: ignore[type-var]
    |            ^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^
    |   File "/home/runner/work/nunchi-bot/nunchi-bot/.venv/lib/python3.11/site-packages/tenacity/asyncio/__init__.py", line 126, in __call__
    |     do = await self.iter(retry_state=retry_state)
    |          ^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^
    |   File "/home/runner/work/nunchi-bot/nunchi-bot/.venv/lib/python3.11/site-packages/tenacity/asyncio/__init__.py", line 171, in iter
    |     result = await action(retry_state)
    |              ^^^^^^^^^^^^^^^^^^^^^^^^^
    |   File "/home/runner/work/nunchi-bot/nunchi-bot/.venv/lib/python3.11/site-packages/tenacity/_utils.py", line 130, in inner
    |     return call(*args, **kwargs)
    |            ^^^^^^^^^^^^^^^^^^^^^
    |   File "/home/runner/work/nunchi-bot/nunchi-bot/.venv/lib/python3.11/site-packages/tenacity/__init__.py", line 482, in exc_check
    |     retry_exc.reraise()
    |   File "/home/runner/work/nunchi-bot/nunchi-bot/.venv/lib/python3.11/site-packages/tenacity/__init__.py", line 216, in reraise
    |     raise self.last_attempt.result()
    |           ^^^^^^^^^^^^^^^^^^^^^^^^^^
    |   File "/opt/hostedtoolcache/Python/3.11.18/x64/lib/python3.11/concurrent/futures/_base.py", line 449, in result
    |     return self.__get_result()
    |            ^^^^^^^^^^^^^^^^^^^
    |   File "/opt/hostedtoolcache/Python/3.11.18/x64/lib/python3.11/concurrent/futures/_base.py", line 401, in __get_result
    |     raise self._exception
    |   File "/home/runner/work/nunchi-bot/nunchi-bot/.venv/lib/python3.11/site-packages/tenacity/asyncio/__init__.py", line 130, in __call__
    |     result = await fn(*args, **kwargs)
    |              ^^^^^^^^^^^^^^^^^^^^^^^^^
    |   File "/home/runner/work/nunchi-bot/nunchi-bot/.venv/lib/python3.11/site-packages/forecasting_tools/ai_models/model_interfaces/retryable_model.py", line 55, in wrapper_with_action
    |     result = await func(self, *args, **kwargs)
    |              ^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^
    |   File "/home/runner/work/nunchi-bot/nunchi-bot/.venv/lib/python3.11/site-packages/forecasting_tools/ai_models/general_llm.py", line 273, in _invoke_with_request_cost_time_and_token_limits_and_retry
    |     direct_call_response = await self._mockable_direct_call_to_model(prompt)
    |                            ^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^
    |   File "/home/runner/work/nunchi-bot/nunchi-bot/.venv/lib/python3.11/site-packages/forecasting_tools/ai_models/general_llm.py", line 292, in _mockable_direct_call_to_model
    |     response = await self._call_litellm_dropping_deprecated_temperature(prompt)
    |                ^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^
    |   File "/home/runner/work/nunchi-bot/nunchi-bot/.venv/lib/python3.11/site-packages/forecasting_tools/ai_models/general_llm.py", line 374, in _call_litellm_dropping_deprecated_temperature
    |     return await self._call_litellm(prompt)
    |            ^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^
    |   File "/home/runner/work/nunchi-bot/nunchi-bot/.venv/lib/python3.11/site-packages/forecasting_tools/ai_models/general_llm.py", line 396, in _call_litellm
    |     response = await acompletion(
    |                ^^^^^^^^^^^^^^^^^^
    |   File "/home/runner/work/nunchi-bot/nunchi-bot/.venv/lib/python3.11/site-packages/litellm/chat_completions/dispatch.py", line 114, in acompletion
    |     return await _ADISPATCH.arun(
    |            ^^^^^^^^^^^^^^^^^^^^^^
    |   File "/home/runner/work/nunchi-bot/nunchi-bot/.venv/lib/python3.11/site-packages/litellm/rust_bridge/dispatch.py", line 114, in arun
    |     return await python(*args, **kwargs)
    |            ^^^^^^^^^^^^^^^^^^^^^^^^^^^^^
    |   File "/home/runner/work/nunchi-bot/nunchi-bot/.venv/lib/python3.11/site-packages/litellm/utils.py", line 2291, in wrapper_async
    |     raise e
    |   File "/home/runner/work/nunchi-bot/nunchi-bot/.venv/lib/python3.11/site-packages/litellm/utils.py", line 2102, in wrapper_async
    |     result = await original_function(*args, **call_kwargs)
    |              ^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^
    |   File "/home/runner/work/nunchi-bot/nunchi-bot/.venv/lib/python3.11/site-packages/litellm/main.py", line 734, in acompletion
    |     raise exception_type(
    |           ^^^^^^^^^^^^^^^
    |   File "/home/runner/work/nunchi-bot/nunchi-bot/.venv/lib/python3.11/site-packages/litellm/litellm_core_utils/exception_mapping_utils.py", line 2730, in exception_type
    |     raise e  # it's already mapped
    |     ^^^^^^^
    |   File "/home/runner/work/nunchi-bot/nunchi-bot/.venv/lib/python3.11/site-packages/litellm/litellm_core_utils/exception_mapping_utils.py", line 2477, in exception_type
    |     _map_openai_exception(
    |   File "/home/runner/work/nunchi-bot/nunchi-bot/.venv/lib/python3.11/site-packages/litellm/litellm_core_utils/exception_mapping_utils.py", line 474, in _map_openai_exception
    |     raise InternalServerError(
    | litellm.exceptions.InternalServerError: litellm.InternalServerError: InternalServerError: OpenAIException - Connection error.
    +------------------------------------

🤖  Running mode=test_questions, publish=yes

Traceback (most recent call last):
  File "/home/runner/work/nunchi-bot/nunchi-bot/main.py", line 781, in <module>
    template_bot.log_report_summary(forecast_reports)
  File "/home/runner/work/nunchi-bot/nunchi-bot/.venv/lib/python3.11/site-packages/forecasting_tools/forecast_bots/forecast_bot.py", line 877, in log_report_summary
    raise RuntimeError(
RuntimeError: 10 errors occurred while forecasting: [ExceptionGroup("1 sub-exceptions -> Error while processing question url: 'https://www.metaculus.com/questions/46224': 1 sub-exceptions -> All 1 research reports/predictions failed: Errors: ['InternalServerError: litellm.InternalServerError: InternalServerError: OpenAIException - Connection error.']", (litellm.InternalServerError: InternalServerError: OpenAIException - Connection error.,)), ExceptionGroup("1 sub-exceptions -> Error while processing question url: 'https://www.metaculus.com/questions/46223': 1 sub-exceptions -> All 1 research reports/predictions failed: Errors: ['InternalServerError: litellm.InternalServerError: InternalServerError: OpenAIException - Connection error.']", (litellm.InternalServerError: InternalServerError: OpenAIException - Connection error.,)), ExceptionGroup("1 sub-exceptions -> Error while processing question url: 'https://www.metaculus.com/questions/45517': 1 sub-exceptions -> All 1 research reports/predictions failed: Errors: ['InternalServerError: litellm.InternalServerError: InternalServerError: OpenAIException - Connection error.']", (litellm.InternalServerError: InternalServerError: OpenAIException - Connection error.,)), ExceptionGroup("1 sub-exceptions -> Error while processing question url: 'https://www.metaculus.com/questions/43327': 1 sub-exceptions -> All 1 research reports/predictions failed: Errors: ['InternalServerError: litellm.InternalServerError: InternalServerError: OpenAIException - Connection error.']", (litellm.InternalServerError: InternalServerError: OpenAIException - Connection error.,)), ExceptionGroup("1 sub-exceptions -> Error while processing question url: 'https://www.metaculus.com/questions/43325': 1 sub-exceptions -> All 1 research reports/predictions failed: Errors: ['InternalServerError: litellm.InternalServerError: InternalServerError: OpenAIException - Connection error.']", (litellm.InternalServerError: InternalServerError: OpenAIException - Connection error.,)), ExceptionGroup("1 sub-exceptions -> Error while processing question url: 'https://www.metaculus.com/questions/43325': 1 sub-exceptions -> All 1 research reports/predictions failed: Errors: ['InternalServerError: litellm.InternalServerError: InternalServerError: OpenAIException - Connection error.']", (litellm.InternalServerError: InternalServerError: OpenAIException - Connection error.,)), ExceptionGroup("1 sub-exceptions -> Error while processing question url: 'https://www.metaculus.com/questions/43324': 1 sub-exceptions -> All 1 research reports/predictions failed: Errors: ['InternalServerError: litellm.InternalServerError: InternalServerError: OpenAIException - Connection error.']", (litellm.InternalServerError: InternalServerError: OpenAIException - Connection error.,)), ExceptionGroup("1 sub-exceptions -> Error while processing question url: 'https://www.metaculus.com/questions/43323': 1 sub-exceptions -> All 1 research reports/predictions failed: Errors: ['InternalServerError: litellm.InternalServerError: InternalServerError: OpenAIException - Connection error.']", (litellm.InternalServerError: InternalServerError: OpenAIException - Connection error.,)), ExceptionGroup("1 sub-exceptions -> Error while processing question url: 'https://www.metaculus.com/questions/43322': 1 sub-exceptions -> All 1 research reports/predictions failed: Errors: ['InternalServerError: litellm.InternalServerError: InternalServerError: OpenAIException - Connection error.']", (litellm.InternalServerError: InternalServerError: OpenAIException - Connection error.,)), ExceptionGroup("1 sub-exceptions -> Error while processing question url: 'https://www.metaculus.com/questions/43321': 1 sub-exceptions -> All 1 research reports/predictions failed: Errors: ['InternalServerError: litellm.InternalServerError: InternalServerError: OpenAIException - Connection error.']", (litellm.InternalServerError: InternalServerError: OpenAIException - Connection error.,))]
```
