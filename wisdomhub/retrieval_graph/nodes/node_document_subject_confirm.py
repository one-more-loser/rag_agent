import json

from langchain.chat_models import init_chat_model

from wisdomhub.config.config import DocumentSubjectConfig, MilvusConfig
from wisdomhub.config.prompt import QUERY_UNDERSTANDING_SYSTEM_PROMPT, QUERY_UNDERSTANDING_USER_PROMPT_TEMPLATE
from wisdomhub.retrieval_graph.base import NodeBase
from wisdomhub.retrieval_graph.state import RetrievalGraphState
from wisdomhub.tool.bgem3_client_tool import get_bge_m3_embedding
from wisdomhub.tool.json_format import json_format
from wisdomhub.tool.logger import logger
from wisdomhub.tool.milvus_client_tool import create_reqs, search_hybrid
from wisdomhub.tool.mongo_client_tool import get_recent_history_list, add_or_update_chat_history, \
    update_document_subjects_and_query


class NodeDocumentSubjectConfirm(NodeBase):
    """
    节点功能：确认用户问题中的核心主体名称。
    """

    # 覆盖基类的 name 属性，标识节点名称
    name: str = "node_document_subject_confirm"

    def process(self, state: RetrievalGraphState):
        """
        节点逻辑   获取对应字段 -> 拿取 最近10条 记忆 -> 转换为prompt需要的格式 -> 发送大模型 得到document_subjects 和`rewritten_query`
                   -> 混合向量检索 -> 更新mongodb -> 更新state中的字段
        :param state: 工作流状态对象
        :return: 更新后的状态对象
        """
        session_id = state.get("session_id","")
        original_query = state.get("original_query","")

        history_chat_list = get_recent_history_list(session_id, limit=10)
        message_id = add_or_update_chat_history(session_id, "user", original_query,)

        history_chat_contents = ""
        for history_chat in reversed(history_chat_list):
            role = history_chat.get("role","")
            text = history_chat.get("text","")
            history_chat_contents += f"{role}: {text}\n"

        llm = init_chat_model(
            api_key = DocumentSubjectConfig.api_key,
            model_provider= DocumentSubjectConfig.model_provider,
            base_url = DocumentSubjectConfig.base_url,
            model = DocumentSubjectConfig.model,
        )

        prompt_messages =[
            {"role": "system", "content": QUERY_UNDERSTANDING_SYSTEM_PROMPT},
            {"role": "user" , "content" : QUERY_UNDERSTANDING_USER_PROMPT_TEMPLATE.format(history_text = history_chat_contents,original_query = original_query)}
        ]

        res = llm.invoke(input=prompt_messages)

        res_json = res.content
        if res_json.startswith("```json"):
            res_json = res_json.replace("```", "").replace("```json", "")
        res_json = json.loads(res_json)
        rewritten_query = res_json.get("rewritten_query","")
        document_subject_list = res_json.get("document_subjects","")



        if document_subject_list:
            document_subject_list = [
                document_subject.strip()
                for document_subject in document_subject_list
                if document_subject.strip()
            ]
        else:
            document_subject_list = []
        if not rewritten_query:
            rewritten_query = original_query

        res = []
        final_search_document_subjects = []
        collection_name = MilvusConfig.document_subject_collection
        if document_subject_list:
            embeddings = get_bge_m3_embedding(document_subject_list)
            reqs = create_reqs(
                dense_data=embeddings.get("dense"),
                sparse_data=embeddings.get("sparse"),
                limit=10,
                dense_anns_field="dense_vector",
                sparse_anns_field="sparse_vector",
            )

            res = search_hybrid(
                collection_name=collection_name,
                reqs=reqs,
                ranker=(0.5, 0.5),
                limit=10,
                output_fields=["document_subject"]
            )

        # 从这里开始是补全逻辑：高分确定、中间分待确认、过低分视为未找到。
        confirmed_score_threshold = 0.75
        pending_score_threshold = 0.50
        confirmed_document_subjects = []
        pending_document_subjects = []
        not_found_document_subjects = []

        for original_subject, search_results in zip(document_subject_list,res,):
            confirmed = [
                item.get("entity", {}).get("document_subject")
                for item in search_results
                if item.get("distance", 0) >= confirmed_score_threshold
            ]

            pending = [
                item.get("entity", {}).get("document_subject")
                for item in search_results
                if pending_score_threshold <= item.get("distance", 0) < confirmed_score_threshold
            ]

            if confirmed:
                confirmed_document_subjects.extend(confirmed)
            elif pending:
                pending_document_subjects.extend(pending)
            else:
                not_found_document_subjects.append(original_subject)

        if not document_subject_list:
            final_search_document_subjects = []
            answer = "未识别到有效的文档主题，请补充文档名称或主题。"
        elif pending_document_subjects:
            final_search_document_subjects = []
            answer = ("请确认你要咨询的问题主题是这些的哪一个？" + ",".join(pending_document_subjects))
        elif not_found_document_subjects:
            final_search_document_subjects = []
            answer = ("未找到以下相关主题：" + ",".join(not_found_document_subjects))

        else:
            final_search_document_subjects = confirmed_document_subjects
            answer = ""

        # 回填
        update_document_subjects_and_query(message_id,document_subjects=final_search_document_subjects,rewritten_query=rewritten_query)

        assistant_message_id = None

        if answer:
            assistant_message_id = add_or_update_chat_history(session_id,"assistant", answer)

        return {
            "rewritten_query": rewritten_query,
            "document_subjects": final_search_document_subjects,
            "message_id": message_id,
            "original_query": original_query,
            "answer": answer,
            "history": get_recent_history_list(session_id, limit=10)
        }

if __name__ == '__main__':
    # 模拟会话历史
    session_id = "test_001"
    add_or_update_chat_history(session_id, "user", "咨询下烫金机。")
    add_or_update_chat_history(session_id, "assistant", "您好。请问是哪个型号")
    add_or_update_chat_history(session_id, "user", "hak180")
    add_or_update_chat_history(session_id, "assistant", "具体有什么问题呢？")

    # 初始化图状态
    init_state = {
        "session_id": "test_001",
        "original_query": "咋用？"
    }

    # 创建节点对象
    node_item_name_confirm = NodeDocumentSubjectConfirm()
    # 执行节点的单元测试
    result = node_item_name_confirm(init_state)
    # 将返回的图状态进行json序列化
    logger.info(json_format(result))

'''
data: [
        [{'document_id': 'f8b62b8a-24a8-5fef-9ab2-efcb3998cd06', 'distance': 0.7175586223602295, 'entity': {'document_subject': 'Brother HAK 180 烫金机产品安全手册'}},
         {'document_id': '70e8cfe4-a910-53c7-bc46-95f29084e6b8', 'distance': 0.3595582842826843, 'entity': {'document_subject': 'Hugging Face Transformers Trainer 训练与评估参数配置'}},
         {'document_id': '1d44aef9-1ae4-5d2c-bfe6-4e8ed2de5399', 'distance': 0.3448682427406311, 'entity': {'document_subject': '基于Django的校园预约打印网站设计与实现'}},
         {'document_id': 'c2fbf2a2-a04b-51ae-b91f-b67071672c2c', 'distance': 0.3335609436035156, 'entity': {'document_subject': 'RS PRO RS-12数字万用表使用与安全说明'}}]]
2026-08-13 15:05:07 - D:\codex_project\rag_agent\wisdomhub\retrieval_graph\base.py:32 - INFO - node_document_subject_confirm 节点执行完成
'''
