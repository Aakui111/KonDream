import json,unittest,httpx
from unittest.mock import patch
from types import SimpleNamespace
from fastapi import HTTPException
from .chat import parse_gemini_reply,parse_reply,send,Chat

def gemini_result(content,reason="STOP"):
    return httpx.Response(200,json={"candidates":[{"finishReason":reason,"content":{"parts":[{"text":content}]}}]})

def result(content,reason="stop"):
    return httpx.Response(200,json={"choices":[{"finish_reason":reason,"message":{"content":content}}]})

class ReplyTests(unittest.IsolatedAsyncioTestCase):
    async def test_recover_missing_japanese(self):
        req = SimpleNamespace(headers={"x-deepseek-key":"test"})
        data = Chat(language="zh_ja", messages=["也许吧", "我挺好奇的。", "哦对了"])
        for raw in ['嗯？怎么啦？', '{"zh":"嗯？怎么啦？","ja":""}']:
            with patch.object(httpx.AsyncClient, "post", side_effect=[
                    result(raw), result("うん？どうしたの？")]) as api:
                self.assertEqual(await send(data, req), {"reply":"嗯？怎么啦？","speech":"うん？どうしたの？"})
                self.assertEqual(api.call_count, 2)
                self.assertNotIn('ja',api.call_args_list[0].kwargs['json']['messages'][2]['content'])
                self.assertEqual(api.call_args.kwargs['json']['messages'][-1]['content'],"嗯？怎么啦？")
        with patch.object(httpx.AsyncClient, "post", side_effect=[
                result("你好呀"), httpx.ReadTimeout("timeout")]):
            self.assertEqual(await send(data,req),dict(reply="你好呀",speech=""))
        self.assertEqual(parse_reply(result('{"zh":"你好","ja_JP":"こんにちは"}'),True)['speech'],'こんにちは')

    def test_parse(self):
        self.assertEqual(parse_reply(result('你好呀'),True),dict(reply='你好呀',speech=''))
        self.assertEqual(parse_reply(result('```json\n{"中文":"你好","日语":"こんにちは"}\n```'),True),dict(reply='你好',speech='こんにちは'))
        for value in ['', '{}','[]','{"zh":']:
            with self.assertRaises(HTTPException) as err:
                parse_reply(result(value),True)
            self.assertNotIn('网络',err.exception.detail)

    async def test_three_turns(self):
        async def fake(client,url,*,json,headers):
            assert len(json['messages'])==6
            assert json['messages'][1]['content']=='你好'
            assert '"zh"' in json['messages'][4]['content']
            return result('{"zh":"挺好的。","ja":"いい感じだよ。"}')
        data=Chat(language='zh_ja',messages=['你好','你好呀','你好','你好你好','你觉得今天怎么样？'])
        req=SimpleNamespace(headers={'x-deepseek-key':'test'})
        with patch.object(httpx.AsyncClient,'post',fake):
            self.assertEqual((await send(data,req))['reply'],'挺好的。')
        with patch.object(httpx.AsyncClient,'post',side_effect=httpx.ReadTimeout('test')):
            with self.assertRaises(HTTPException) as err:
                await send(data,req)
            self.assertEqual(err.exception.status_code,504)

    async def test_gemini_send_and_parse(self):
        self.assertEqual(
            parse_gemini_reply(gemini_result('{"zh":"你好呀！","ja":"こんにちは！"}'), True),
            {"reply": "你好呀！", "speech": "こんにちは！"},
        )
        for reason, code in (("MAX_TOKENS", 502), ("SAFETY", 502)):
            with self.assertRaises(HTTPException) as err:
                parse_gemini_reply(gemini_result("你好", reason), False)
            self.assertEqual(err.exception.status_code, code)

        data = Chat(model="gemini-3.5-flash-lite", language="zh_ja", messages=["你好"])
        with self.assertRaises(HTTPException) as err:
            await send(data, SimpleNamespace(headers={}))
        self.assertEqual(err.exception.status_code, 401)

        async def fake(client, url, *, json, headers):
            self.assertIn("models/gemini-3.5-flash-lite:generateContent", url)
            self.assertNotIn("key=", url)
            self.assertEqual(headers["x-goog-api-key"], "gem-test")
            self.assertEqual(json["generationConfig"]["responseMimeType"], "application/json")
            self.assertIn("systemInstruction", json)
            return gemini_result('{"zh":"KONKON好狐！","ja":"コンコンキーツネ！"}')

        with patch.object(httpx.AsyncClient, "post", fake):
            res = await send(data, SimpleNamespace(headers={"x-gemini-key": "gem-test"}))
        self.assertEqual(res, {"reply": "KONKON好狐！", "speech": "コンコンキーツネ！"})
