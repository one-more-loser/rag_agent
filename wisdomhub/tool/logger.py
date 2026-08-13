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
if not any(getattr(item, "_wisdomhub_handler", False) for item in logger.handlers):
    handler = logging.StreamHandler()
    handler._wisdomhub_handler = True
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

    # 模块被测试环境重复加载时不再重复添加同一个项目日志处理器。
    logger.addHandler(handler)

for noisy_logger in ("openai", "httpcore", "httpx", "urllib3"):
    logging.getLogger(noisy_logger).setLevel(logging.WARNING)

if __name__ == '__main__':
    logger.debug('This is a debug message')
    logger.info('This is an info message')
    logger.warning('This is a warning message')
    logger.error('This is an error message')
    logger.critical('This is a critical message')

