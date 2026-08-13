import time

from pymongo import MongoClient

from wisdomhub.config.config import MongoConfig

mongo_client = None
def get_mongo_client():
    global mongo_client
    if not mongo_client:
        mongo_client = MongoClient(MongoConfig.mongo_url)
    return mongo_client

collection = None
db = None
def get_mongo_collection():
    '''
    MongoDB
    └── rag_agent 数据库
        └── chat_history 集合
            ├── 聊天记录文档1
            ├── 聊天记录文档2
            └── 聊天记录文档3
    '''
    global collection
    global db
    mongo_client = get_mongo_client()
    if db is None:
        db = mongo_client[MongoConfig.mongo_db_name]
    if collection is None:
        collection = db["chat_history"]
        collection.create_index([("session_id",1),("ts",-1)]) #使用session_id升序和ts时间倒叙作为联合索引
    return collection


def get_recent_history_list(session_id, limit = 10):
    collection = get_mongo_collection()
    # 获取最近的聊天记录列表  find 查询多条  find_one 查询一条
    # 下面介绍一下游标 find() 返回的是游标 Cursor，可以表示零条、一条或多条结果,且它不会立刻把所有数据加载进内存。
    # 游标不是查询到的数据本身，而是一个负责逐步获取和遍历查询结果的对象。 游标是一次性消费的东西,如果你打印了,然后再return 但是游标因为打印被消费过了,那么你再return 就没有数据了
    result = collection.find({"session_id": session_id}).sort("ts",-1).limit(limit)
    return list(result)


def add_or_update_chat_history(session_id,role,text,rewritten_query=None,document_subjects=None,ts=None,_id=None):
    '''
    根据 _id 判断是否存在，如果存在则更新，否则插入
    '''
    collection = get_mongo_collection()
    if _id :
        data = {
            "session_id": session_id,
            "role": role,
            "text": text,
            "rewritten_query": rewritten_query,
            "document_subjects": document_subjects,
            "ts": ts or time.time()
        }
        collection.update_one({"_id": _id}, {"$set": data})
        return _id
    else:
       data = {
            "session_id": session_id,
            "role": role,
            "text": text,
            "rewritten_query": rewritten_query,
            "document_subjects": document_subjects,
            "ts": ts or time.time()
        }
       result = collection.insert_one(data)
       # print(result.inserted_id)
       return result.inserted_id

def clear_history(session_id):
    collection = get_mongo_collection()
    collection.delete_many({"session_id": session_id})

def update_document_subjects_and_query(
    _id,
    document_subjects=None,
    rewritten_query=None,
):
    '''
    这是只更新当前 message_id 的策略
    '''
    collection = get_mongo_collection()
    date = {
        "document_subjects": document_subjects,
        "rewritten_query": rewritten_query,
    }
    collection.update_one({'_id': _id}, {"$set": date})
