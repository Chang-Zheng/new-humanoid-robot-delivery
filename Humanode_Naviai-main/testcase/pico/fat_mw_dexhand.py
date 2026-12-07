#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""出厂测试：中间件-灵巧手模块（Pico 本机直跑版）

对应 testcase/wa1/fat/fat_mw_dexhand.py 与 testcase/wa2/fat/fat_mw_dexhand.py，
**18 个动作逐条对齐**（两个机型的原脚本除 docstring 与节点名外完全相同）。

为什么这份能直接在 Pico 上跑、而 movej 那份原本不行：
  灵巧手的服务类型是**运行时动态解析**的（rosservice.get_service_type() +
  roslib.message.get_service_class()），只依赖 ROS 自带的 rosservice / roslib；
  而 movej 脚本第一行就 `from upperlimb.srv import MoveJ`，那必须先 catkin_make
  出 Python 模块。所以本脚本不需要镜像、不需要编译。

依赖：rospy / rosservice / roslib.message / sensor_msgs / yaml（+ 标准库）

用法：
    python3 fat_mw_dexhand.py --model WA2 --data-dir ./data
    python3 fat_mw_dexhand.py --model WA2 --dry-run        # 只走流程，不下发
    python3 fat_mw_dexhand.py --model WA2 --max-step 2     # 只做前 2 步
    python3 fat_mw_dexhand.py --model WA2 --strict         # 关节未到位即判失败
"""
import argparse
import collections
import os
import random
import sys
import threading
import time
import traceback

import rospy
import rosservice
import roslib.message
from sensor_msgs.msg import JointState

try:
    import yaml
except Exception:                                    # pragma: no cover
    yaml = None


# ── 服务与话题 ────────────────────────────────────────────────────────────
SERVICE_PREFIX = '/zj_humanoid/hand'
SERVICE_NAMES = collections.OrderedDict([
    ('gesture_left', SERVICE_PREFIX + '/gesture_switch/left'),
    ('gesture_right', SERVICE_PREFIX + '/gesture_switch/right'),
    ('gesture_dual', SERVICE_PREFIX + '/gesture_switch/dual'),
    ('joint_left', SERVICE_PREFIX + '/joint_switch/left'),
    ('joint_right', SERVICE_PREFIX + '/joint_switch/right'),
    ('joint_dual', SERVICE_PREFIX + '/joint_switch/dual'),
])
JOINT_TOPIC = SERVICE_PREFIX + '/joint_states'

# 步骤表：仅用于 --list-steps 展示，执行顺序以 main() 里的调用为准（两者必须一致，
# 测试 test_pico_dexhand_93 会比对「列举条数 == 实际执行条数」）。
STEP_TITLES = (
    '双手恢复 reset 状态',
    '左手手势控制<随机>',
    '右手手势控制<随机>',
    '双手恢复 reset 状态',
    '双手手势控制, 左手: <随机>, 右手: <随机>',
    '双手恢复 reset 状态',
    '双手恢复 reset 状态',
    '左手关节控制测试，位置<joints1>',
    '左手关节控制测试，位置<joints2>',
    '左手关节控制测试，位置<joints3>',
    '右手关节控制测试，位置<joints1>',
    '右手关节控制测试，位置<joints2>',
    '右手关节控制测试，位置<joints3>',
    '双手关节控制测试，位置<joints1+joints1>',
    '双手关节控制测试，位置<joints2+joints2>',
    '双手关节控制测试，位置<joints3+joints3>',
    '双手恢复 reset 状态',
    '检查关节状态数据帧正确性',
)
HAND_DOF = 6                                          # 单手 6 个关节

# 请求字段候选名：不同版本 srv 可能叫 gesture / gestures，joints / positions
_REQUEST_FIELDS = ('gesture', 'gestures', 'joints', 'joint_positions',
                   'joints_position', 'data', 'target')


class StopRequested(Exception):
    """达到 --max-step 上限或用户中断"""


# ── 日志：与 movej 的 Pico 版同一套格式，零第三方依赖 ──────────────────────
# ⚠️ 不要加时间戳：GUI 用 r'\[(OK|FAIL)\]\s*(.+)' 取动作名，前缀一旦带时间戳，
#    动作名里就混进秒级时间，两条执行路径的报告再也合不到一起。
def _print(level, text):
    print('[%s] %s' % (level, text), flush=True)


def log_info(text):
    _print('INFO', text)


def log_ok(text):
    _print('OK', text)


def log_warn(text):
    _print('WARN', text)


def log_fail(text):
    _print('FAIL', text)


# ── 灵巧手客户端 ──────────────────────────────────────────────────────────
class HandClient(object):
    """只依赖 ROS 原生能力的灵巧手客户端（不 import pylib）"""

    def __init__(self, node_name, srv_timeout=10.0, frame_timeout=5.0):
        self.srv_timeout = float(srv_timeout)
        self.frame_timeout = float(frame_timeout)
        self._srv_cache = {}
        self._frames = collections.deque(maxlen=30)
        self._lock = threading.Lock()
        self._sub = None
        if not rospy.core.is_initialized():
            rospy.init_node(node_name, anonymous=True)
        self._sub = rospy.Subscriber(JOINT_TOPIC, JointState,
                                     self._on_joints, queue_size=10)
        # 等第一帧，避免「第一个动作读不到状态」
        self.wait_frame(self.frame_timeout)

    # —— 订阅 ——
    def _on_joints(self, msg):
        with self._lock:
            self._frames.append(msg)

    def latest(self):
        with self._lock:
            return self._frames[-1] if self._frames else None

    def wait_frame(self, timeout=None):
        """等到一帧新的关节状态；超时返回 None（不抛异常）"""
        deadline = time.time() + (timeout if timeout is not None else self.frame_timeout)
        while time.time() < deadline and not rospy.is_shutdown():
            if self.latest() is not None:
                return self.latest()
            time.sleep(0.05)
        return self.latest()

    def positions(self):
        """返回 (left_pos, right_pos, left_names, right_names)，无帧时返回 None"""
        msg = self.latest()
        if msg is None:
            return None
        pos = list(getattr(msg, 'position', []) or [])
        names = list(getattr(msg, 'name', []) or [])
        if len(pos) < HAND_DOF * 2:
            return None
        return (pos[:HAND_DOF], pos[HAND_DOF:HAND_DOF * 2],
                names[:HAND_DOF], names[HAND_DOF:HAND_DOF * 2])

    def shutdown(self):
        try:
            if self._sub is not None:
                self._sub.unregister()
        except Exception:
            pass

    # —— 服务类型动态解析 ——
    def srv_class(self, service_name):
        if service_name in self._srv_cache:
            return self._srv_cache[service_name]
        type_str = rosservice.get_service_type(service_name)
        if not type_str:
            raise RuntimeError('无法获取服务类型: %s' % service_name)
        cls = roslib.message.get_service_class(type_str)
        if cls is None:
            raise RuntimeError('无法加载服务类 %s (%s)' % (type_str, service_name))
        self._srv_cache[service_name] = cls
        return cls

    @staticmethod
    def build_request(req_class, payload):
        """按字段名填请求，退化到「只有一个字段」。

        不用位置参数直接调用 proxy(list)：不同版本的 srv 字段名与字段数不一致，
        位置传参一旦错位就是「把关节角当手势名发出去」，宁可显式报错。
        """
        slots = list(getattr(req_class, '__slots__', []) or [])
        if not slots:
            raise RuntimeError('服务请求类型没有字段: %s' % req_class.__name__)
        target = None
        for name in _REQUEST_FIELDS:
            if name in slots:
                target = name
                break
        if target is None:
            if len(slots) == 1:
                target = slots[0]
            else:
                raise RuntimeError('无法判定请求字段，候选: %s' % ', '.join(slots))
        request = req_class()
        setattr(request, target,
                list(payload) if isinstance(payload, (list, tuple)) else payload)
        return request

    def call(self, key, payload):
        service_name = SERVICE_NAMES[key]
        srv_class = self.srv_class(service_name)
        rospy.wait_for_service(service_name, timeout=self.srv_timeout)
        proxy = rospy.ServiceProxy(service_name, srv_class)
        return proxy(self.build_request(srv_class._request_class, payload))

    @staticmethod
    def response_ok(response):
        if response is None:
            return False, '无响应'
        success = getattr(response, 'success', False)
        message = str(getattr(response, 'message', '') or '')
        if not success:
            return False, message or '服务回复 success=False'
        return True, message

    # —— 到位比对 ——
    @staticmethod
    def diff(actual, names, target, tolerance):
        """返回超差明细列表；空列表表示全部到位"""
        if actual is None:
            return ['未取到关节状态']
        if len(actual) != len(target):
            return ['关节维度不匹配: 实际 %d，目标 %d' % (len(actual), len(target))]
        detail = []
        for i, (a, t) in enumerate(zip(actual, target)):
            if abs(a - t) > tolerance:
                name = names[i] if names and len(names) > i else '关节%d' % i
                detail.append('%s 实际=%.4f 目标=%.4f 误差=%.4f>%.4f'
                              % (name, a, t, abs(a - t), tolerance))
        return detail


# ── 执行器 ────────────────────────────────────────────────────────────────
class Runner(object):

    def __init__(self, client, gesture_cfg, joint_limits, tolerance_override,
                 lenient, dry_run, check_delay, max_step, gesture_wait=2.0):
        self.client = client
        self.gesture = gesture_cfg
        self.limits = joint_limits
        self.tolerance_override = tolerance_override
        self.lenient = lenient
        self.dry_run = dry_run
        self.check_delay = float(check_delay)
        self.gesture_wait = float(gesture_wait)
        self.max_step = int(max_step or 0)
        self.step = 0
        self.failures = 0
        self.records = []          # [(名字, 是否通过)]

    # —— 单步骨架 ——
    def begin(self, name):
        if self.max_step and self.step >= self.max_step:
            raise StopRequested()
        self.step += 1
        label = '%d. %s' % (self.step, name)
        log_info(label)
        return label

    def ok(self, label):
        log_ok(label)
        self.records.append((label, True))

    def fail(self, label, reason):
        log_fail(label)
        print('  原因: %s' % reason, flush=True)
        self.records.append((label, False))
        self.failures += 1

    def _settle(self):
        """服务返回后等手到位再读关节状态（原厂写死 2 s，这里可配）"""
        if self.gesture_wait > 0:
            time.sleep(self.gesture_wait)
        if self.check_delay > 0:
            time.sleep(self.check_delay)

    def _tolerance(self, fallback):
        if self.tolerance_override is not None:
            return float(self.tolerance_override)
        return float(fallback)

    def _verify(self, label, target, tolerance, side):
        """读一帧关节状态并与目标比对。

        默认以**原厂判据**为准：超差只告警、仍算通过 —— 原实现里
        `if not is_reached:` 后面的 `return False` 是被注释掉的（pylib/middleware/
        hand.py 每个 *_and_check 都是如此）。灵巧手指关节有齿隙和柔性，
        0.02 rad 的标称容差现场经常差一点点，直接改判失败会让步骤4 大面积变红。
        `--strict` 才按真实误差判失败。
        """
        frame = self.client.positions()
        if frame is None:
            self.fail(label, '未取到灵巧手关节状态')
            return False
        left_pos, right_pos, left_names, right_names = frame
        if side == 'left':
            actual, names = left_pos, left_names
        elif side == 'right':
            actual, names = right_pos, right_names
        else:
            return True            # dual 由调用方分别校验
        detail = self.client.diff(actual, names, target, tolerance)
        if detail:
            if self.lenient:
                log_warn('  %s' % '；'.join(detail))
                log_warn('  以上超差按原厂判据不计失败（如需严格判定加 --strict）')
                return True
            self.fail(label, '位置超差: ' + '；'.join(detail))
            return False
        return True

    # —— 动作封装 ——
    def gesture_dual(self, names, left_target, right_target, tolerance):
        label = self.begin('双手恢复 reset 状态' if names == ['reset', 'reset']
                           else '双手手势控制, 左手: %s, 右手: %s' % (names[0], names[1]))
        if self.dry_run:
            log_info('  (dry-run) 跳过下发 %s' % names)
            self.ok(label)
            return True
        try:
            response = self.client.call('gesture_dual', names)
        except Exception as exc:
            self.fail(label, '服务调用异常: %s' % exc)
            return False
        good, message = self.client.response_ok(response)
        if not good:
            self.fail(label, '服务返回失败: %s' % message)
            return False
        self._settle()
        if not self._verify(label, left_target, tolerance, 'left'):
            return False
        if not self._verify(label, right_target, tolerance, 'right'):
            return False
        self.ok(label)
        return True

    def gesture_one(self, side, name, target, tolerance):
        label = self.begin('%s手手势控制%s' % ('左' if side == 'left' else '右', name))
        if self.dry_run:
            log_info('  (dry-run) 跳过下发 %s' % name)
            self.ok(label)
            return True
        try:
            response = self.client.call('gesture_%s' % side, [name])
        except Exception as exc:
            self.fail(label, '服务调用异常: %s' % exc)
            return False
        good, message = self.client.response_ok(response)
        if not good:
            self.fail(label, '服务返回失败: %s' % message)
            return False
        self._settle()
        if not self._verify(label, target, tolerance, side):
            return False
        self.ok(label)
        return True

    def joint_one(self, side, joints, tolerance):
        label = self.begin('%s手关节控制测试，位置%s'
                           % ('左' if side == 'left' else '右', list(joints)))
        if self.dry_run:
            log_info('  (dry-run) 跳过下发 %d 个关节' % len(joints))
            self.ok(label)
            return True
        try:
            response = self.client.call('joint_%s' % side, joints)
        except Exception as exc:
            self.fail(label, '服务调用异常: %s' % exc)
            return False
        good, message = self.client.response_ok(response)
        if not good:
            self.fail(label, '服务返回失败: %s' % message)
            return False
        self._settle()
        if not self._verify(label, joints, tolerance, side):
            return False
        self.ok(label)
        return True

    def joint_dual(self, joints, tolerance):
        label = self.begin('双手关节控制测试，位置%s' % list(joints))
        if self.dry_run:
            log_info('  (dry-run) 跳过下发 %d 个关节' % len(joints))
            self.ok(label)
            return True
        try:
            response = self.client.call('joint_dual', joints)
        except Exception as exc:
            self.fail(label, '服务调用异常: %s' % exc)
            return False
        good, message = self.client.response_ok(response)
        if not good:
            self.fail(label, '服务返回失败: %s' % message)
            return False
        self._settle()
        if not self._verify(label, joints[:HAND_DOF], tolerance, 'left'):
            return False
        if not self._verify(label, joints[HAND_DOF:HAND_DOF * 2], tolerance, 'right'):
            return False
        self.ok(label)
        return True

    def frame_check(self):
        label = self.begin('检查关节状态数据帧正确性')
        if self.dry_run:
            log_info('  (dry-run) 跳过数据帧检查')
            self.ok(label)
            return True
        # 原实现的 get_current_joint_states_and_check 要求 name/position/effort/header
        # 齐全；header 是 JointState 的定长字段，缺了基本等于消息类型不对，一并保留。
        msg = self.client.latest()
        if msg is None:
            self.fail(label, '未获取到任何关节状态消息')
            return False
        if not hasattr(msg, 'header'):
            self.fail(label, '数据帧缺少必要字段: header')
            return False
        for field in ('name', 'position'):
            if not list(getattr(msg, field, []) or []):
                self.fail(label, '数据帧的 %s 字段为空' % field)
                return False
        frame = self.client.positions()
        if frame is None:
            self.fail(label, '关节状态维度不足 %d' % (HAND_DOF * 2))
            return False
        left_pos, right_pos, left_names, right_names = frame
        for side, pos, names in (('左手', left_pos, left_names),
                                 ('右手', right_pos, right_names)):
            if len(pos) != len(names):
                self.fail(label, '%s position 与 name 长度不一致: %d vs %d'
                          % (side, len(pos), len(names)))
                return False
        self.ok(label)
        return True


# ── 参数与数据 ────────────────────────────────────────────────────────────
def load_yaml(path):
    if yaml is None:
        raise RuntimeError('缺少 PyYAML，无法读取参数文件')
    with open(path, 'r', encoding='utf-8') as fp:
        return yaml.safe_load(fp)


def build_joint_sets(limits):
    """复刻原脚本的 joints1/2/3 三组极值组合"""
    joints1 = [limits['Thumb']['upperLimit'], limits['MCP']['lowerLimit'],
               limits['Index']['lowerLimit'], limits['Middle']['lowerLimit'],
               limits['Ring']['lowerLimit'], limits['Pinky']['lowerLimit']]
    joints2 = [limits['Thumb']['lowerLimit'], limits['MCP']['upperLimit'],
               limits['Index']['lowerLimit'], limits['Middle']['lowerLimit'],
               limits['Ring']['lowerLimit'], limits['Pinky']['lowerLimit']]
    joints3 = [limits['Thumb']['lowerLimit'], limits['MCP']['lowerLimit'],
               limits['Index']['upperLimit'], limits['Middle']['upperLimit'],
               limits['Ring']['upperLimit'], limits['Pinky']['upperLimit']]
    return joints1, joints2, joints3


def parse_args(argv):
    parser = argparse.ArgumentParser(description='灵巧手出厂测试（Pico 本机直跑）')
    parser.add_argument('--model', default='WA1', help='机型标记，仅用于日志与节点名')
    parser.add_argument('--data-dir', default='', help='含 gesture.yaml / joint_limit.yaml 的目录')
    parser.add_argument('--tolerance', type=float, default=None,
                        help='统一覆盖容差 [rad]，默认用 yaml 里的值')
    parser.add_argument('--check-delay', type=float, default=0.0,
                        help='动作到位后再多等的时间 [s]')
    parser.add_argument('--gesture-wait', type=float, default=2.0,
                        help='服务返回后等待手到位的时间 [s]，默认 2.0（与原脚本一致）')
    parser.add_argument('--srv-timeout', type=float, default=10.0,
                        help='等待服务出现的超时 [s]')
    parser.add_argument('--frame-timeout', type=float, default=5.0,
                        help='等待关节状态首帧的超时 [s]')
    parser.add_argument('--seed', type=int, default=None,
                        help='随机手势种子；固定它可让两条执行路径抽到同一组手势')
    parser.add_argument('--strict', action='store_true',
                        help='关节未到位即判失败（默认按原厂判据只告警）')
    parser.add_argument('--dry-run', action='store_true', help='只走流程，不下发任何服务')
    parser.add_argument('--max-step', type=int, default=0, help='只执行前 N 步')
    parser.add_argument('--list-steps', action='store_true', help='仅列出步骤名后退出')
    return parser.parse_args(argv)


def main(argv=None):
    args = parse_args(argv if argv is not None else sys.argv[1:])

    if args.list_steps:
        print('共 18 个动作（%s）' % args.model.upper(), flush=True)
        for index, title in enumerate(STEP_TITLES, 1):
            print('  %d. %s' % (index, title), flush=True)
        print('EXIT_CODE=0', flush=True)
        return 0

    base = args.data_dir or os.path.join(os.getcwd(), 'data')
    gesture_path = os.path.join(base, 'gesture.yaml')
    limit_path = os.path.join(base, 'joint_limit.yaml')
    for path in (gesture_path, limit_path):
        if not os.path.isfile(path):
            log_fail('参数文件不存在: %s' % path)
            print('EXIT_CODE=2', flush=True)
            return 2

    try:
        gesture_cfg = load_yaml(gesture_path)
        joint_limits = load_yaml(limit_path)
    except Exception as exc:
        log_fail('参数文件解析失败: %s' % exc)
        print('EXIT_CODE=2', flush=True)
        return 2

    gestures = [k for k in gesture_cfg.keys() if k != 'reset']
    if not gestures or 'reset' not in gesture_cfg:
        log_fail('gesture.yaml 缺少 reset 或候选手势')
        print('EXIT_CODE=2', flush=True)
        return 2

    if args.seed is not None:
        random.seed(args.seed)

    log_info('机型: %s  候选手势: %d 个' % (args.model.upper(), len(gestures)))
    log_info('参数目录: %s' % base)
    tolerance_default = float(joint_limits.get('Tolerance', 0.02))
    log_info('关节容差: %.4f rad（%s）'
             % (args.tolerance if args.tolerance is not None else tolerance_default,
                '命令行覆盖' if args.tolerance is not None else
                ('严格判定' if args.strict else '原厂判据：超差只告警')))

    client = None
    if args.dry_run:
        log_info('(dry-run) 不连接 ROS，也不下发任何服务')
    else:
        try:
            client = HandClient('%s_fat_middleware_dexhand' % args.model.lower(),
                                srv_timeout=args.srv_timeout,
                                frame_timeout=args.frame_timeout)
        except Exception as exc:
            log_fail('灵巧手客户端初始化失败: %s' % exc)
            for line in traceback.format_exc().strip().splitlines()[-3:]:
                print('      ' + line, flush=True)
            print('EXIT_CODE=2', flush=True)
            return 2
        frame = client.positions()
        if frame is None:
            log_warn('启动时尚未收到 %s 的关节状态（后续动作里会再等）' % JOINT_TOPIC)
        else:
            log_info('关节状态已就绪：左手 %d 维 / 右手 %d 维'
                     % (len(frame[0]), len(frame[1])))

    runner = Runner(client, gesture_cfg, joint_limits, args.tolerance,
                    lenient=not args.strict, dry_run=args.dry_run,
                    check_delay=args.check_delay, max_step=args.max_step,
                    gesture_wait=args.gesture_wait)

    joints1, joints2, joints3 = build_joint_sets(joint_limits)
    tol_joint = runner._tolerance(tolerance_default)
    reset_left = gesture_cfg['reset']['left_position']
    reset_right = gesture_cfg['reset']['right_position']
    tol_reset = runner._tolerance(gesture_cfg['reset'].get('tolerance', 0.01))

    try:
        # 1
        if not runner.gesture_dual(['reset', 'reset'], reset_left, reset_right, tol_reset):
            return _finish(runner, 1)
        # 2 左手势（随机）
        pick_left = random.choice(gestures)
        if not runner.gesture_one('left', pick_left,
                                  gesture_cfg[pick_left]['left_position'],
                                  runner._tolerance(gesture_cfg[pick_left].get('tolerance', 0.01))):
            return _finish(runner, 1)
        # 3 右手势（随机）
        pick_right = random.choice(gestures)
        if not runner.gesture_one('right', pick_right,
                                  gesture_cfg[pick_right]['right_position'],
                                  runner._tolerance(gesture_cfg[pick_right].get('tolerance', 0.01))):
            return _finish(runner, 1)
        # 4 reset
        if not runner.gesture_dual(['reset', 'reset'], reset_left, reset_right, tol_reset):
            return _finish(runner, 1)
        # 5 双手随机手势
        dual_left = random.choice(gestures)
        dual_right = random.choice(gestures)
        if not runner.gesture_dual([dual_left, dual_right],
                                   gesture_cfg[dual_left]['left_position'],
                                   gesture_cfg[dual_right]['right_position'],
                                   runner._tolerance(gesture_cfg[dual_right].get('tolerance', 0.01))):
            return _finish(runner, 1)
        # 6 reset
        if not runner.gesture_dual(['reset', 'reset'], reset_left, reset_right, tol_reset):
            return _finish(runner, 1)
        # 7 reset（原脚本此处连做两次）
        if not runner.gesture_dual(['reset', 'reset'], reset_left, reset_right, tol_reset):
            return _finish(runner, 1)
        # 8-10 左手三组极值
        for joints in (joints1, joints2, joints3):
            if not runner.joint_one('left', joints, tol_joint):
                return _finish(runner, 1)
        # 11-13 右手三组极值
        for joints in (joints1, joints2, joints3):
            if not runner.joint_one('right', joints, tol_joint):
                return _finish(runner, 1)
        # 14-16 双手三组极值
        for joints in (joints1, joints2, joints3):
            if not runner.joint_dual(joints + joints, tol_joint):
                return _finish(runner, 1)
        # 17 reset
        if not runner.gesture_dual(['reset', 'reset'], reset_left, reset_right, tol_reset):
            return _finish(runner, 1)
        # 18 数据帧检查
        if not runner.frame_check():
            return _finish(runner, 1)
    except StopRequested:
        log_info('已达 --max-step %d，提前结束' % args.max_step)
    except KeyboardInterrupt:
        log_warn('用户中断')
        return _finish(runner, 130)
    finally:
        if client is not None:
            client.shutdown()

    return _finish(runner, 0)


def _finish(runner, exit_code):
    total = runner.step
    if runner.failures:
        exit_code = exit_code or 1
    print('', flush=True)
    log_info('共执行 %d 个动作，失败 %d 个' % (total, runner.failures))
    print('Test Result: %s' % ('Fail' if exit_code not in (0, 130) else 'Pass'), flush=True)
    print('EXIT_CODE=%d' % exit_code, flush=True)
    return exit_code


if __name__ == '__main__':
    sys.exit(main())
