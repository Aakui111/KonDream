import json
import shutil
import subprocess
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import AsyncMock, patch

import httpx

from . import history_store, memory_store


def conversation(count, first=0):
    return [
        {"role": "pet" if i % 2 else "user", "text": f"第{i}条消息，今天也想和你多聊一会儿。"}
        for i in range(first, first + count)
    ]


class StorageTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        for store, name in ((history_store, "history"), (memory_store, "memory")):
            self.enterContext(patch.object(store, "STORE_PATH", self.root / f"{name}.json"))
            self.enterContext(patch.object(store, "_LEGACY_PATH", self.root / f"old_{name}.json"))

    def client(self):
        from .server import make_app

        transport = httpx.ASGITransport(app=make_app())
        return httpx.AsyncClient(transport=transport, base_url="http://127.0.0.1")

    async def test_legacy_history_and_resume_across_characters(self):
        async with self.client() as client:
            for character in ("fubuki", "mio", "sora"):
                url = f"/chat/history/c_{character}_long"
                messages = conversation(202)
                messages[-1]["speech"] = "こんにちは！"
                for count in (200, 202):
                    result = await client.put(url, json={"character": character, "messages": messages[:count]})
                    self.assertEqual(result.status_code, 200)
                saved = (await client.get(url)).json()
                self.assertEqual(saved["start"], 2)
                self.assertEqual(saved["messages"], messages[2:])
                saved["messages"].extend(conversation(2, 202))
                (await client.put(url, json=saved)).raise_for_status()
                resumed = (await client.get(url)).json()
                self.assertEqual(resumed["character"], character)
                self.assertEqual(resumed["start"], 4)
                self.assertEqual(resumed["messages"], saved["messages"][2:])
            oversized = await client.put(url, content=b" " * (2 * 1024 * 1024 + 1),
                                         headers={"content-type": "application/json"})
            self.assertEqual(oversized.status_code, 413)

    async def test_long_conversation_keeps_latest_messages(self):
        async with self.client() as client:
            await client.put("/chat/history/c_long", json={"messages": conversation(200)})
            title = (await client.get("/chat/history/c_long")).json()["title"]
            for start in (2, 4):
                saved = await client.put("/chat/history/c_long", json={
                    "start": start, "messages": conversation(200, start)})
                self.assertEqual(saved.status_code, 200)
            loaded = (await client.get("/chat/history/c_long")).json()
        self.assertEqual(loaded["start"], 4)
        self.assertEqual(loaded["title"], title)
        self.assertEqual(len(loaded["messages"]), 200)
        self.assertIn("第203条", loaded["messages"][-1]["text"])

    async def test_long_conversation_keeps_making_memories(self):
        summarize = AsyncMock(return_value="用户喜欢聊天")
        async with self.client() as client:
            with patch("pet_voice.chat._summarize_messages", summarize):
                for total in range(20, 261, 20):
                    start = max(0, total - 200)
                    messages = conversation(total - start, start)
                    for message in messages:
                        message["text"] += "长" * 150
                    done = await client.post("/chat/memory/summarize", json={
                        "conv_id": "c_long", "start": start, "messages": messages})
                    self.assertEqual(done.status_code, 200)
                    self.assertEqual((done.json()["created"], done.json()["cursor"]), (True, total))
                    lines = summarize.call_args.args[0].splitlines()
                    self.assertEqual(len(lines), 20)
                    self.assertIn(f"第{total - 20}条", lines[0])
                    self.assertIn(f"第{total - 1}条", lines[-1])

    async def test_summary_stores_memory_for_the_spoken_character(self):
        summarize = AsyncMock(return_value="用户喜欢聊天")
        async with self.client() as client:
            with patch("pet_voice.chat._summarize_messages", summarize):
                done = await client.post("/chat/memory/summarize", json={
                    "conv_id": "c_mixed1", "character": "sora", "messages": conversation(20)})
                self.assertEqual(done.status_code, 200)
            listed = {character: (await client.get(
                "/chat/memory", params={"character": character})).json()["items"]
                for character in ("sora", "fubuki")}
        self.assertEqual([m["text"] for m in listed["sora"]], ["用户喜欢聊天"])
        self.assertEqual(listed["fubuki"], [])
        self.assertIn("用户喜欢聊天", memory_store.memory_prompt_block(character="sora"))
        self.assertNotIn("用户喜欢聊天", memory_store.memory_prompt_block(character="fubuki"))

    def test_memories_without_character_fall_back_to_the_id(self):
        memory_store.add_memory("c_mio_old1", "mio 的记忆", 20)
        memory_store.add_memory("c_old1", "默认的记忆", 20)
        memory_store.add_memory("import_me", "导入的记忆", 0)
        texts = {character: {m["text"] for m in memory_store.list_memories(character=character)}
                 for character in ("fubuki", "mio", "sora")}
        self.assertEqual(texts["mio"], {"mio 的记忆", "导入的记忆"})
        self.assertEqual(texts["fubuki"], {"默认的记忆", "导入的记忆"})
        self.assertEqual(texts["sora"], {"导入的记忆"})

    async def test_summary_skips_messages_that_are_gone(self):
        memory_store.add_memory("c_long", "旧摘要", 20)
        summarize = AsyncMock(return_value="用户喜欢聊天")
        async with self.client() as client:
            with patch("pet_voice.chat._summarize_messages", summarize):
                done = await client.post("/chat/memory/summarize", json={
                    "conv_id": "c_long", "start": 60, "messages": conversation(200, 60)})
        self.assertEqual(done.json()["cursor"], 80)
        self.assertIn("第60条", summarize.call_args.args[0].splitlines()[0])

    async def test_summary_waits_for_a_full_set_of_messages(self):
        summarize = AsyncMock(return_value="用户喜欢聊天")
        async with self.client() as client:
            with patch("pet_voice.chat._summarize_messages", summarize):
                done = await client.post("/chat/memory/summarize", json={
                    "conv_id": "c_long", "start": 60, "messages": conversation(10, 60)})
        self.assertEqual(done.json(), {"created": False, "cursor": 0})
        summarize.assert_not_called()

    async def test_summary_request_still_has_a_limit(self):
        async with self.client() as client:
            done = await client.post("/chat/memory/summarize", content=b" " * (2 * 1024 * 1024 + 1),
                                     headers={"content-type": "application/json"})
        self.assertEqual(done.status_code, 413)

    def test_damaged_files_are_kept(self):
        for store, write in (
            (history_store, lambda: history_store.save_conversation("c_new1", conversation(2))),
            (memory_store, lambda: memory_store.add_memory("c_new1", "新的记忆", 20)),
        ):
            for damaged in (b'{"c_old1": {"messages": [', b"\xff\xfe\x00", b"[]"):
                with self.subTest(store=store.__name__, damaged=damaged):
                    for old in self.root.iterdir():
                        old.unlink()
                    path = store.STORE_PATH
                    path.write_bytes(damaged)
                    self.assertEqual(history_store.list_conversations(), [])
                    self.assertEqual(memory_store.list_memories(), [])
                    self.assertEqual(path.read_bytes(), damaged)
                    write()
                    self.assertIn("c_new1", path.read_text(encoding="utf-8"))
                    backups = list(self.root.glob(f"{path.stem}.damaged-*.json"))
                    self.assertEqual([b.read_bytes() for b in backups], [damaged])

    def test_unreadable_file_is_not_replaced(self):
        history_store.save_conversation("c_old1", conversation(2))
        before = history_store.STORE_PATH.read_bytes()
        with patch.object(Path, "read_text", side_effect=PermissionError):
            self.assertEqual(history_store.list_conversations(), [])
            with self.assertRaises(PermissionError):
                history_store.save_conversation("c_new1", conversation(2))
        self.assertEqual(history_store.STORE_PATH.read_bytes(), before)

    def test_confirmed_memories_outlive_summaries(self):
        memory_store.add_memory("import_me", "我对花生过敏", 0)
        memory_store.add_memory("mio_lore", "大神澪擅长占卜", 0)
        for i in range(60):
            memory_store.add_memory(f"c_{i:04}", f"摘要{i}", 20)
        texts = [m["text"] for m in json.loads(
            memory_store.STORE_PATH.read_text(encoding="utf-8"))["memories"]]
        self.assertEqual(len(texts), memory_store.MAX_MEMORIES)
        self.assertEqual(texts, ["我对花生过敏", "大神澪擅长占卜", *(f"摘要{i}" for i in range(22, 60))])

    @unittest.skipUnless(shutil.which("node"), "Node.js is not installed")
    def test_page_sends_the_latest_messages(self):
        source = (Path(__file__).with_name("web") / "chat.js").read_text(encoding="utf-8")
        body = source[source.index("async function saveTranscript"):source.index("function renderConversation")]
        script = """
const MAX_SAVED_MESSAGES=200;
let transcript=[],transcriptStart=0,conversationId='c_test',sent=[];
const el=()=>({value:'deepseek-flash'}),activeCharId=()=>'fubuki';
globalThis.fetch=async(url,o)=>{sent.push([url,JSON.parse(o.body)]);return {ok:true}};
""" + body + """
(async()=>{
  const out=[];
  for(const [start,count] of [[0,18],[0,20],[0,202],[0,220],[20,200],[20,202]]){
    sent=[];transcriptStart=start;
    transcript=Array.from({length:count},(_,i)=>({role:i%2?'pet':'user',text:String(start+i)}));
    await saveTranscript();
    out.push(sent.map(([url,b])=>[url,b.start,b.messages.length,b.messages[0].text]));
  }
  let warnings=0,requests=0;
  globalThis.showSaveToast=()=>warnings++;
  globalThis.fetch=async()=>{requests++;return {ok:false}};
  transcriptStart=0;transcript=transcript.slice(0,20);
  await saveTranscript();
  if(warnings!==1||requests!==1)throw Error('Failed saves must warn and skip summarization');
  console.log(JSON.stringify(out));
})();
"""
        run = subprocess.run(["node", "-e", script], capture_output=True, encoding="utf-8", timeout=30)
        self.assertEqual(run.returncode, 0, run.stderr)
        save, summary = "/chat/history/c_test", "/chat/memory/summarize"
        self.assertEqual(json.loads(run.stdout), [
            [[save, 0, 18, "0"]],
            [[save, 0, 20, "0"], [summary, 0, 20, "0"]],
            [[save, 2, 200, "2"]],
            [[save, 20, 200, "20"], [summary, 20, 200, "20"]],
            [[save, 20, 200, "20"], [summary, 20, 200, "20"]],
            [[save, 22, 200, "22"]],
        ])


if __name__ == "__main__":
    unittest.main()
