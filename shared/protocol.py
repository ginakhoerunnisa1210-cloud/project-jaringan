"""Protokol: satu pesan = satu baris JSON (diakhiri \n).
REQUEST : {"type":"REQUEST","id":1,"action":"LOGIN","data":{...}}
RESPONSE: {"type":"RESPONSE","id":1,"action":"LOGIN","status":"SUCCESS|ERROR","message":"","data":{...}}
EVENT   : {"type":"EVENT","event":"NEW_BID","data":{...}}   (broadcast dari server, tanpa id)
"""
import json

REQUESTS = ["REGISTER","LOGIN","GET_BALANCE","GET_ROOMS","CREATE_ROOM","ADD_ITEM","JOIN_ROOM",
            "GET_PARTICIPANTS","START_AUCTION","PLACE_BID","SEND_MESSAGE","END_AUCTION",
            "GET_AUCTION_HISTORY","GET_BID_HISTORY"]
EVENTS = ["PARTICIPANT_JOINED","AUCTION_STARTED","NEW_BID","NEW_MESSAGE","BALANCE_UPDATED",
          "AUCTION_ENDED","AUCTION_WINNER"]

def encode(obj: dict) -> bytes:
    return (json.dumps(obj, ensure_ascii=False) + "\n").encode("utf-8")

def decode(line: bytes) -> dict:
    return json.loads(line.decode("utf-8"))

def response(req, status, message="", data=None):
    return {"type":"RESPONSE","id":req.get("id"),"action":req.get("action"),
            "status":status,"message":message,"data":data or {}}

def event(name, data=None):
    return {"type":"EVENT","event":name,"data":data or {}}
