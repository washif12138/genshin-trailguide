from PySide6.QtWidgets import *
from PySide6.QtCore import Qt,QPointF
from PySide6.QtGui import QColor,QPainter,QFont,QPen

def defaults():
    return [dict(size=22,fg='#69ddff',bg='#051018',alpha=100,fill=86,x=50,y=96),
            dict(size=18,fg='#92f1cf',bg='#102127',alpha=100,fill=100,x=37,y=3)]

def place(widget,style,rect):
    x,y,w,h=rect
    widget.move(x+round((w-widget.width())*style['x']/100),
                y+round((h-widget.height())*style['y']/100))

def decorate(label,s):
    bg=QColor(s['bg'])
    label.setWindowOpacity(s['alpha']/100)
    label.setStyleSheet(f"QLabel{{color:{s['fg']};background:rgba({bg.red()},{bg.green()},{bg.blue()},{round(s['fill']*2.55)});font:bold {s['size']}px 'Microsoft YaHei';padding:8px 14px;border-radius:8px}}")

class Canvas(QWidget):
    def __init__(self,editor):
        super().__init__()
        self.editor=editor
        self.setFixedSize(640,360)
        self.boxes={}
        self.drag=None
        self.setCursor(Qt.OpenHandCursor)
    def paintEvent(self,event):
        p=QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.fillRect(self.rect(),QColor('#344e61'))
        p.setPen(QColor('#446476'))
        for x in range(0,641,40):p.drawLine(x,0,x,360)
        for y in range(0,361,40):p.drawLine(0,y,640,y)
        p.setPen(QColor('#aecbd2'))
        p.drawEllipse(20,13,68,68)
        p.drawText(self.rect(),Qt.AlignCenter,'拖动两个文字框调整位置')
        p.drawRect(493,264,132,76)
        for i,txt in enumerate(('字幕   传送到前方的传送点','识别状态   ↗  23%  ·  播放')):
            s=self.editor.styles[i]
            font=QFont('Microsoft YaHei')
            font.setPixelSize(max(11,round(s['size']*.58)))
            font.setBold(True)
            p.setFont(font)
            box=p.fontMetrics().boundingRect(txt).adjusted(-9,-7,9,7)
            box.moveTo(round((self.width()-box.width())*s['x']/100),round((self.height()-box.height())*s['y']/100))
            self.boxes[i]=box
            p.setOpacity(s['alpha']/100)
            bg=QColor(s['bg'])
            bg.setAlphaF(s['fill']/100)
            p.fillRect(box,bg)
            p.setPen(QColor(s['fg']))
            p.drawText(box,Qt.AlignCenter,txt)
            p.setOpacity(1)
            if self.editor.which.currentIndex()==i:
                p.setPen(QPen(QColor('#7cf2d5'),1,Qt.DashLine))
                p.drawRect(box.adjusted(0,0,-1,-1))
        p.end()
    def mousePressEvent(self,e):
        for i in reversed(self.boxes):
            r=self.boxes[i]
            if r.contains(e.position().toPoint()):
                self.editor.which.setCurrentIndex(i)
                self.drag=i,e.position()-QPointF(r.topLeft())
                return
    def mouseReleaseEvent(self,e):self.drag=None
    def mouseMoveEvent(self,e):
        if self.drag is None:return
        i,offset=self.drag
        pos=e.position()-offset
        box=self.boxes[i]
        self.editor.fields['x'].setValue(round(100*pos.x()/(self.width()-box.width())))
        self.editor.fields['y'].setValue(round(100*pos.y()/(self.height()-box.height())))

class Editor(QDialog):
    def __init__(self,owner):
        super().__init__(owner)
        self.setWindowTitle('字幕与识别状态 · 独立外观设置')
        self.styles=[dict(s) for s in owner.styles]
        root=QVBoxLayout(self)
        self.which=QComboBox()
        self.which.addItems(['游戏内字幕','识别状态框'])
        self.canvas=Canvas(self)
        root.addWidget(self.canvas)
        root.addWidget(self.which)
        grid=QGridLayout()
        root.addLayout(grid)
        self.fields={}
        for i,(k,name) in enumerate([('size','字号'),('alpha','整体不透明度'),('fill','背景不透明度'),('x','水平位置'),('y','垂直位置')]):
            w=QSpinBox()
            w.setRange(12 if k=='size' else 0,60 if k=='size' else 100)
            w.setSuffix(' px' if k=='size' else '%')
            grid.addWidget(QLabel(name),i//3,i%3*2)
            grid.addWidget(w,i//3,i%3*2+1)
            self.fields[k]=w
            w.valueChanged.connect(lambda n,key=k:self.change(key,n))
        self.colors={}
        for i,(k,name) in enumerate([('fg','字体颜色'),('bg','背景颜色')]):
            b=QPushButton(name)
            b.clicked.connect(lambda _,key=k:self.pick(key))
            self.colors[k]=b
            grid.addWidget(b,2,2*i,1,2)
        for i,(text,fn) in enumerate([('恢复本项默认',self.reset),('取消',self.reject),('保存',self.accept)]):
            b=QPushButton(text)
            b.clicked.connect(fn)
            grid.addWidget(b,3,i*2,1,2)
        self.which.currentIndexChanged.connect(self.refresh)
        self.refresh()
    def reset(self):
        i=self.which.currentIndex()
        self.styles[i]=defaults()[i]
        self.refresh()
    def change(self,k,n):
        self.styles[self.which.currentIndex()][k]=n
        self.canvas.update()
    def pick(self,k):
        s=self.styles[self.which.currentIndex()]
        c=QColorDialog.getColor(QColor(s[k]),self)
        if c.isValid():
            self.change(k,c.name())
            self.refresh()
    def refresh(self):
        s=self.styles[self.which.currentIndex()]
        for k,w in self.fields.items():
            w.blockSignals(True)
            w.setValue(s[k])
            w.blockSignals(False)
        for k,b in self.colors.items():
            b.setStyleSheet(f"border-left:20px solid {s[k]}")
            b.setText(('字体颜色  ' if k=='fg' else '背景颜色  ')+s[k])
        self.canvas.update()
