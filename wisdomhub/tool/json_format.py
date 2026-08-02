import json

def json_format(date):
    '''
    将json格式化输出
    不适用 ascil 编码格式
    缩进单位 = 4 个空格
    dumps 序列化
    loads 反序列化
    '''
    return json.dumps(date, ensure_ascii=False, indent=4)
if __name__ == '__main__':
    json_format()