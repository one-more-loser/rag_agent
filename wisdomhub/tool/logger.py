import logging
import colorlog
'''
前备知识,logger是日志记录器，handler是日志处理器，formatter是日志格式化器。
日志等级 : DEBUG < INFO < WARNING < ERROR < CRITICAL
设置 DEBUG 级别，表示这个等级以上级别的日志都会被记录。

fmt: 日志格式化字符串，可以包含以下变量：
    %(log_color)s: 日志颜色
    %(asctime)s: 日志时间
    %(pathname)s: 日志文件路径
    %(lineno)d: 日志文件行号
    %(levelname)s: 日志级别
    %(message)s: 日志消息

这样 后面的 文件调用logger 就会使用这样的日志格式
'''


logger  = logging.getLogger()
logging.getLogger("logger")

logger.setLevel(logging.DEBUG) # 设置日志级别为DEBUG
# 设置 日志处理器
handler = logging.StreamHandler()
handler.setFormatter(colorlog.ColoredFormatter(
    '%(log_color)s%(asctime)s - %(pathname)s:%(lineno)d - %(levelname)s - %(message)s',
    datefmt='%Y-%m-%d %H:%M:%S',
    log_colors={
            'DEBUG': 'cyan',
            'INFO': 'green',
            'WARNING': 'yellow',
            'ERROR': 'red',
            'CRITICAL': 'bold_red',
        }
))

# 将日志处理器添加到日志记录器中
logger.addHandler(handler)

if __name__ == '__main__':
    logger.debug('This is a debug message')
    logger.info('This is an info message')
    logger.warning('This is a warning message')
    logger.error('This is an error message')
    logger.critical('This is a critical message')

