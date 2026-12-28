"""导入的规则保存在用户配置中，原文件移动后仍然可用。"""
import json
from pathlib import Path

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (QWidget, QVBoxLayout, QHBoxLayout, QLabel,
    QPushButton, QListWidget, QListWidgetItem, QFileDialog, QMessageBox,
    QPlainTextEdit, QSplitter, QStackedWidget, QFrame, QTextBrowser, QApplication)

from pause_rules import parse_group


# 仅在说明页展示，加载规则仍然只读取用户导入的文件。
EXAMPLE = """{
  "name": "宝箱攻略",
  "version": 1,
  "rules": [
    {
      "keywords": ["传送到", "传送点"],
      "delay": 5,
      "cooldown": 15,
      "resume": "map_match"
    },
    {
      "keywords": ["镇守"],
      "delay": 0,
      "cooldown": 20,
      "resume": "manual"
    }
  ]
}"""

GUIDE = """
<h3>如何使用</h3>
<p>复制右侧示例，修改后以 UTF-8 编码保存成 .json 文件。每个文件放一组规则。
返回暂停设置，导入文件并勾选规则组，开启「使用已勾选的字幕规则组」。开始跟跑后，需能读取当前分 P 的字幕。</p>
<h3>文件参数 · 全部必填</h3>
<p><b>name</b>　非空组名。导入同名组时会询问是否替换。</p>
<p><b>version</b>　格式版本，填写整数 1。</p>
<p><b>rules</b>　规则数组，至少包含一条规则。</p>
<h3>每条规则的参数</h3>
<p><b>keywords</b>　非空字符串数组。字幕包含任一关键词就匹配，忽略空白字符。</p>
<p><b>delay</b>　匹配后等待多少视频秒再暂停。填 0 表示立即暂停。</p>
<p><b>cooldown</b>　暂停成功后所有规则共用的冷却秒数。填 0 表示不冷却，同一句字幕可能再次触发。</p>
<p>两个时间都填非负数字，可用小数。按视频进度计时，暂停时不计时，后退或换 P 清空冷却。</p>
<p><b>resume</b>　恢复方式，必须填写下列值之一。</p>
<p><b>map_match</b>　连续三次确认地图匹配后恢复，无需开启距离控制。</p>
<p><b>manual</b>　保持暂停，按 ↑ 或在播放器中手动继续。</p>
<h3>多组同时使用</h3>
<p>同一句命中多条规则时，优先选择延迟最长的一条。延迟相同时优先选 manual。
已进入延迟倒计时后，不再接收新口令。</p>
<p>手动继续播放后，程序会等你再次跟上才恢复距离控制和字幕识别暂停。</p>
"""


class PausePages(QStackedWidget):
    """暂停设置及字幕规则的二级说明页。"""
    def __init__(self, distance, subtitle, panel):
        super().__init__()
        self.setObjectName('pausePages')
        page = QWidget()
        root = QVBoxLayout(page)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(10)
        self.addWidget(page)

        def section(name):
            card = QFrame()
            card.setObjectName('pauseCard')
            layout = QVBoxLayout(card)
            layout.setContentsMargins(14, 9, 14, 10)
            layout.setSpacing(7)
            bar = QHBoxLayout()
            title = QLabel(name)
            title.setObjectName('sectionTitle')
            bar.addWidget(title)
            bar.addStretch()
            layout.addLayout(bar)
            root.addWidget(card)
            return layout, bar

        top, _ = section('自动暂停')
        top.addWidget(distance)
        bottom, bar = section('字幕识别暂停')
        self.helpButton = QPushButton('参数说明与 JSON 示例  ›')
        bar.addWidget(self.helpButton)
        bottom.addWidget(subtitle)
        bottom.addWidget(panel, 1)
        root.setStretch(1, 1)

        help_page = QWidget()
        guide = QVBoxLayout(help_page)
        guide.setContentsMargins(0, 0, 0, 0)
        self.addWidget(help_page)
        titlebar = QHBoxLayout()
        self.backButton = QPushButton('‹  返回暂停设置')
        titlebar.addWidget(self.backButton)
        titlebar.addStretch()
        titlebar.addWidget(QLabel('字幕识别暂停  /  参数说明与 JSON 示例'))
        guide.addLayout(titlebar)

        content = QSplitter()
        self.instructions = QTextBrowser()
        self.instructions.setHtml(GUIDE)
        self.example = QPlainTextEdit(EXAMPLE)
        self.example.setReadOnly(True)
        content.addWidget(self.instructions)
        content.addWidget(self.example)
        content.setSizes([380, 325])
        content.setChildrenCollapsible(False)
        guide.addWidget(content, 1)
        foot = QHBoxLayout()
        self.copyButton = QPushButton('复制 JSON 示例')
        self.copyStatus = QLabel('示例仅供参考，导入后才生效。')
        foot.addWidget(self.copyStatus)
        foot.addStretch()
        foot.addWidget(self.copyButton)
        guide.addLayout(foot)
        self.copyButton.clicked.connect(self.copy_example)
        self.helpButton.clicked.connect(self.show_help)
        self.backButton.clicked.connect(lambda: self.setCurrentIndex(0))

    def show_help(self):
        self.copyStatus.setText('示例仅供参考，导入后才生效。')
        self.setCurrentIndex(1)

    def copy_example(self):
        QApplication.clipboard().setText(EXAMPLE)
        self.copyStatus.setText('已复制。请保存为 UTF-8 编码的 .json 文件后导入。')


class RulePanel(QWidget):
    changed = Signal(object)
    KEY = 'captionGroupsV1'

    def __init__(self, cfg):
        super().__init__()
        self.cfg = cfg
        self.groups = {}
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        self.summary = QLabel()
        self.summary.setWordWrap(True)
        self.summary.setObjectName('note')
        root.addWidget(self.summary)
        split = QSplitter()
        self.items = QListWidget()
        self.items.setMinimumWidth(180)
        self.detail = QPlainTextEdit()
        self.detail.setReadOnly(True)
        self.detail.setPlaceholderText('请选择已导入的规则组查看内容')
        split.addWidget(self.items)
        split.addWidget(self.detail)
        split.setSizes([240, 420])
        root.addWidget(split, 1)
        bar = QHBoxLayout()
        root.addLayout(bar)
        self.selection_buttons = []
        for label, slot in [('导入 JSON', self.load_files), ('导出所选组', self.save_file),
                            ('删除所选组', self.remove_group)]:
            button = QPushButton(label)
            button.clicked.connect(slot)
            bar.addWidget(button)
            if slot != self.load_files:
                self.selection_buttons.append(button)
        self.items.currentRowChanged.connect(self.show_group)
        self.items.itemChanged.connect(self.commit)
        try:
            rows = json.loads(cfg.value(self.KEY, '[]'))
            for row in rows:
                self.put(parse_group(row['group']), row['enabled'] is True)
        except (TypeError, ValueError, KeyError, RecursionError):
            self.detail.setPlaceholderText('部分本地配置无法读取，请重新导入 JSON 文件。')
        self.show_group()
        self.publish()

    def put(self, group, enabled):
        self.items.blockSignals(True)
        try:
            if group.name in self.groups:
                item = self.items.findItems(group.name, Qt.MatchExactly)[0]
            else:
                item = QListWidgetItem(group.name, self.items)
            self.groups[group.name] = group
            item.setCheckState(Qt.Checked if enabled else Qt.Unchecked)
            self.items.setCurrentItem(item)
        finally:
            self.items.blockSignals(False)
        self.show_group()

    def selected(self):
        item = self.items.currentItem()
        return self.groups.get(item.text()) if item else None

    def show_group(self, *_):
        group = self.selected()
        self.detail.setPlainText(group.export() if group else '')
        for button in self.selection_buttons:
            button.setEnabled(group is not None)

    def entries(self):
        for index in range(self.items.count()):
            item = self.items.item(index)
            yield self.groups[item.text()], item.checkState() == Qt.Checked

    def publish(self):
        enabled = [g for g, on in self.entries() if on]
        rules = tuple(r for group in enabled for r in group.rules)
        self.summary.setText(
            f'已勾选 {len(enabled)} / {len(self.groups)} 组，共 {len(rules)} 条规则。可勾选多组。'
            if self.groups else '尚未导入规则。请导入 JSON 文件并勾选要使用的规则组。')
        self.changed.emit(rules)
        return rules

    def commit(self, *_):
        rows = [dict(group=json.loads(g.export()), enabled=on) for g, on in self.entries()]
        self.cfg.setValue(self.KEY, json.dumps(rows, ensure_ascii=False))
        self.publish()

    def load_files(self):
        paths, _ = QFileDialog.getOpenFileNames(self, '导入字幕暂停规则', '', 'JSON (*.json)')
        for path in paths:
            try:
                group = parse_group(json.loads(Path(path).read_text(encoding='utf-8-sig')))
            except (OSError, ValueError, RecursionError) as exc:
                QMessageBox.warning(self, '导入失败', f'{Path(path).name}\n{exc}')
                continue
            if group.name in self.groups:
                if QMessageBox.question(self, '替换同名组', f'用新文件替换「{group.name}」吗？',
                                        QMessageBox.Yes | QMessageBox.No,
                                        QMessageBox.No) != QMessageBox.Yes:
                    continue
            self.put(group, True)
            self.commit()

    def save_file(self):
        group = self.selected()
        if not group:
            return
        path, _ = QFileDialog.getSaveFileName(self, '导出字幕暂停规则', 'rules.json', 'JSON (*.json)')
        if path:
            try:
                Path(path).write_text(group.export(), encoding='utf-8')
            except OSError as exc:
                QMessageBox.warning(self, '导出失败', str(exc))

    def remove_group(self):
        group = self.selected()
        if group and QMessageBox.question(self, '删除规则组',
                f'从行迹移除「{group.name}」？原 JSON 文件会保留。',
                QMessageBox.Yes | QMessageBox.No, QMessageBox.No) == QMessageBox.Yes:
            self.items.takeItem(self.items.currentRow())
            del self.groups[group.name]
            self.show_group()
            self.commit()
