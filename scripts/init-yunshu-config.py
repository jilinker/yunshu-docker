"""云枢客户端用户配置初始化工具

在图形界面启动前按环境变量或默认企业配置写入 yunshuCorpcode

@author ajie
"""

import json
import os
from pathlib import Path
import sys


def read_json_dict(path):
    """读取指定路径的 JSON 对象

    @param path 目标文件路径
    @return 解析后的字典 文件不存在或内容无效时返回空字典
    """
    if not path.is_file():
        return {}
    try:
        data = json.loads(path.read_text(encoding='utf-8'))
    except (OSError, ValueError) as exc:
        print(f'Warning: ignoring invalid JSON in {path}: {exc}', file=sys.stderr)
        return {}
    return data if isinstance(data, dict) else {}


def resolve_corp_code(env_value, app_config_path):
    """解析启动阶段需要写入的企业代码

    @param env_value 环境变量传入的企业代码
    @param app_config_path 客户端默认配置文件路径
    @return 去除首尾空白后的企业代码 未配置时返回空字符串
    """
    explicit = (env_value or '').strip()
    if explicit:
        return explicit
    app_config = read_json_dict(app_config_path)
    default_code = app_config.get('corpcode')
    return default_code.strip() if isinstance(default_code, str) else ''


def sync_corp_code(config_path, app_config_path, env_value):
    """同步企业代码到云枢前端配置文件

    显式传入环境变量时覆盖原有企业代码
    未传入时仅在缺失企业代码的情况下回填默认值

    @param config_path 前端配置文件路径
    @param app_config_path 客户端默认配置文件路径
    @param env_value 环境变量传入的企业代码
    @return 是否实际更新了配置文件
    """
    config = read_json_dict(config_path)
    explicit = (env_value or '').strip()
    current = config.get('yunshuCorpcode')
    current_code = current.strip() if isinstance(current, str) else ''

    if explicit:
        target_code = explicit
    elif current_code:
        return False
    else:
        target_code = resolve_corp_code('', app_config_path)

    if not target_code or target_code == current_code:
        return False

    config['yunshuCorpcode'] = target_code
    config_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = config_path.with_suffix('.json.tmp')
    tmp_path.write_text(
        json.dumps(config, ensure_ascii=False, indent='\t') + '\n',
        encoding='utf-8',
    )
    os.replace(tmp_path, config_path)
    return True


def main():
    """命令行入口

    @return 进程退出码
    """
    config_path = Path(
        os.environ.get('YUNSHU_GUI_CONFIG', '/home/yunshu/.config/YunshuCross/config.json')
    )
    app_config_path = Path(
        os.environ.get('YUNSHU_APP_CONFIG', '/var/lib/yunshu/config/app_config.json')
    )
    sync_corp_code(config_path, app_config_path, os.environ.get('YUNSHU_CORP_CODE', ''))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
