"""One full-duplex WebSocket per voice turn, using the HTTP stream's event format."""

import asyncio
import json

from fastapi import HTTPException, WebSocket, WebSocketDisconnect


async def receive(socket):
    message = await socket.receive()
    if message["type"] == "websocket.disconnect":
        raise WebSocketDisconnect(message.get("code", 1000))
    text = message.get("text")
    if text is None or len(text) > 16384:
        raise ValueError("Expected a small JSON text frame")
    data = json.loads(text)
    if not isinstance(data, dict):
        raise ValueError("Expected a JSON object")
    return data


async def voice_socket(socket: WebSocket, desk, initial, delta):
    origin = socket.headers.get("origin")
    if origin and origin != "http://" + socket.headers.get("host", ""):
        await socket.close(code=1008)
        return

    await socket.accept()
    turn = None
    tasks = []
    close_code = 1000
    disconnected = False
    try:
        data = await asyncio.wait_for(receive(socket), 15)
        turn = desk.begin(initial.model_validate(data))
        turn.attached = True
        await socket.send_json({"type": "started", "id": turn.id})

        async def read_text():
            while True:
                item = await receive(socket)
                if item == {"interrupt": True}:
                    turn.cancel()
                    return
                payload = delta.model_validate(item)
                turn.feed(payload.text, payload.final)

        async def produce():
            async for raw in desk.events(turn):
                await socket.send_text(raw.decode("utf8").rstrip())

        reader = asyncio.create_task(read_text())
        sender = asyncio.create_task(produce())
        tasks = [reader, sender]
        done, _ = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
        if reader in done:
            reader.result()
        await sender
    except WebSocketDisconnect:
        disconnected = True
    except (ValueError, HTTPException, TimeoutError) as exc:
        close_code = 1008
        if turn:
            turn.cancel()
        if tasks:
            tasks[1].cancel()
            await asyncio.gather(tasks[1], return_exceptions=True)
        reason = exc.detail if isinstance(exc, HTTPException) else "请检查首帧配置、追加文本和结束标志。"
        await socket.send_json({"type": "error", "message": reason})
    finally:
        if turn:
            desk.finish(turn)
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        if not disconnected:
            await socket.close(code=close_code)
