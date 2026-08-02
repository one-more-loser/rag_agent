from pathlib import Path

from wisdomhub.ingestion_graph.base import BaseNode
from wisdomhub.ingestion_graph.state import ImportGraphState
from wisdomhub.tool.logger import logger


class NodeStart(BaseNode):
    '''
    入口节点 : 任务分发( md / pdf )
    '''
    name = 'node_start'

    def process(self,state:ImportGraphState):
        '''
        防御性编程
        '''
        local_file_path = state.get('local_file_path','')
        if not local_file_path:
            logger.error('local_file_path is empty')
            raise ValueError('local_file_path is empty')

        local_file_path_obj = Path(local_file_path)
        if not local_file_path_obj.exists():
            logger.error('local_file does not exist')
            raise ValueError('local_file does not exist')


        # 分发任务
        file_title = local_file_path_obj.stem
        suffix = local_file_path_obj.suffix
        if suffix.lower() == '.pdf':
            return {
                'file_title': file_title,
                'pdf_path': local_file_path,
                'is_pdf_read_enabled' : True,
            }
        elif suffix.lower() == '.md':
            return {
                'file_title': file_title,
                'md_path': local_file_path,
                'is_md_read_enabled': True,
            }
        else:
            logger.error('unsupported file type')
            raise ValueError('unsupported file type: {suffix}')




