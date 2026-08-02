from abc import abstractmethod, ABC

from wisdomhub.tool.logger import logger


class BaseNode(ABC):
    # 类属性, 节点的唯一标识符,子类必须重写
    name = 'BaseNode'

    def __init__(self):
        if self.name == 'BaseNode':
            raise Exception(f'{self.__class__.__name__}')

    @abstractmethod
    def process(self,state):
        pass


    def __call__(self,state):
        try:
            logger.info(f'Node {self.name} starting')
            result = self.process(state)
            logger.info(f'Node {self.name} done')
            return result
        except Exception as e:
            logger.error(f'{self.name} failed with error: {e}')
            raise e
