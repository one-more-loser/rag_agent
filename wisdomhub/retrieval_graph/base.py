"""
查询流程节点基类

定义统一的节点接口规范，提供通用功能
"""
from abc import abstractmethod, ABC

from wisdomhub.retrieval_graph.state import RetrievalGraphState
from wisdomhub.tool.logger import logger


class NodeBase(ABC):

    name: str = "node_base"

    def __init__(self):
        '''
        强制子类设置name
        '''
        if self.name == "node_base":
            raise ValueError(f"{self.__class__.__name__} 必须设置name属性 ")

    def __call__(self, state: RetrievalGraphState) :
        '''
        节点执行入口
        '''
        try:
            logger.info(f"{self.name} 节点开始执行")

            result = self.process(state)

            logger.info(f"{self.name} 节点执行完成")

            return result
        except Exception as e:
            logger.error(f"{self.name} 节点执行失败: {e}")
            raise

    @abstractmethod
    def process(self, state: RetrievalGraphState):
        '''
        节点具体业务逻辑
        '''
        pass