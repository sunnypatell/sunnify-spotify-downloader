# -*- coding: utf-8 -*-

# the main window's card, written by hand. the preview panel lives in sunnify_ui.py.


from PyQt6 import QtCore, QtGui, QtWidgets

from sunnify_ui import CheckBox, ElidedLabel, GearButton, ProgressLine, WrappedLabel, ui_font


class Ui_MainWindow(object):
    def setupUi(self, MainWindow):
        MainWindow.setObjectName("MainWindow")
        MainWindow.resize(750, 500)
        MainWindow.setStyleSheet("QFrame#frame, #previewPanel{\n"
"    background-color: qlineargradient(spread:pad, x1:1.072045, y1:0.124, x2:0.368, y2:1, stop:0.227273 rgba(80, 214, 255, 255), stop:0.806818 rgba(112, 32,213,255));\n"
"    border-radius:10px;\n"
"}\n"
"QFrame#frame QLabel{\n"
"    color: white;\n"
"}\n"
"QPushButton#Closed{\n"
"    background-color: rgba(0, 0,0, 0);\n"
"    color:rgba(10,15,155,255);\n"
"    \n"
"    border-radius:5px;\n"
"}\n"
"QPushButton#Closed:hover{\n"
"    color:rgba(250,223,11,255);\n"
"}\n"
"QPushButton#Closed:pressed{\n"
"    padding-left:1px;\n"
"    padding-top:1px;\n"
"    background-color:rgba(150,123,111,255);\n"
"}\n"
"QLineEdit#PlaylistLink{\n"
"    background-color:rgba(0,0,0,0);\n"
"    border:2px solid rgba(0,0,0,0);\n"
"    border-bottom-color: rgba(1,100,100,255);\n"
"    color:rgb(0,0,0);\n"
"    padding-bottom:7px;\n"
"}\n"
"\n"
"\n"
"QPushButton#Select_Home{\n"
"    background-color: rgba(0, 0,0, 0);\n"
"    color:rgba(10,15,155,255);\n"
"    border-radius:5px;\n"
"}\n"
"\n"
"QPushButton#Select_Home:hover{\n"
"    color:rgba(250,223,11,255);\n"
"}\n"
"\n"
"QPushButton#Select_Home:pressed{\n"
"    padding-left:1px;\n"
"    padding-top:1px;\n"
"    background-color:rgba(150,123,111,255);\n"
"}\n"
"QPushButton#SettingsBtn{\n"
"    background-color: rgba(0, 0,0, 0);\n"
"    color:rgba(10,15,155,255);\n"
"    border-radius:5px;\n"
"}\n"
"QPushButton#SettingsBtn:hover{\n"
"    color:rgba(250,223,11,255);\n"
"}\n"
"QPushButton#SettingsBtn:pressed{\n"
"    padding-left:1px;\n"
"    padding-top:1px;\n"
"    background-color:rgba(150,123,111,255);\n"
"}\n"
"QPushButton#DownloadBtn{\n"
"    background-color: rgba(30, 215, 96, 200);\n"
"    color: white;\n"
"    border-radius: 5px;\n"
"    font-weight: bold;\n"
"}\n"
"QPushButton#DownloadBtn:hover{\n"
"    background-color: rgba(30, 215, 96, 255);\n"
"}\n"
"QPushButton#DownloadBtn:pressed{\n"
"    padding-left:1px;\n"
"    padding-top:1px;\n"
"    background-color: rgba(20, 180, 80, 255);\n"
"}\n"
"")
        self.centralwidget = QtWidgets.QWidget(MainWindow)
        self.centralwidget.setObjectName("centralwidget")
        self.frame = QtWidgets.QFrame(self.centralwidget)
        self.frame.setGeometry(QtCore.QRect(30, 20, 320, 460))
        self.frame.setFrameShape(QtWidgets.QFrame.Shape.StyledPanel)
        self.frame.setFrameShadow(QtWidgets.QFrame.Shadow.Raised)
        self.frame.setObjectName("frame")
        self.title = QtWidgets.QLabel(self.frame)
        self.title.setGeometry(QtCore.QRect(60, 10, 200, 35))
        self.title.setMaximumSize(QtCore.QSize(16777204, 16777215))
        font = QtGui.QFont()
        font.setFamily("Arial")
        font.setPixelSize(21)
        font.setBold(True)
        font.setWeight(QtGui.QFont.Weight.Bold)
        self.title.setFont(font)
        self.title.setScaledContents(True)
        self.title.setAlignment(QtCore.Qt.AlignmentFlag.AlignCenter)
        self.title.setObjectName("title")
        self.Closed = QtWidgets.QPushButton(self.frame)
        self.Closed.setGeometry(QtCore.QRect(290, 10, 20, 20))
        self.Closed.setMaximumSize(QtCore.QSize(20, 20))
        font = QtGui.QFont()
        font.setPixelSize(13)
        self.Closed.setFont(font)
        self.Closed.setObjectName("Closed")
        self.SettingsBtn = GearButton(self.frame)
        self.SettingsBtn.setGeometry(QtCore.QRect(265, 10, 20, 20))
        self.SettingsBtn.setMaximumSize(QtCore.QSize(20, 20))
        self.SettingsBtn.setObjectName("SettingsBtn")
        self.linkRow = QtWidgets.QWidget(self.frame)
        self.linkRow.setGeometry(QtCore.QRect(20, 65, 280, 40))
        self.linkRow.setObjectName("linkRow")
        self.linkRowLayout = QtWidgets.QHBoxLayout(self.linkRow)
        self.linkRowLayout.setContentsMargins(0, 0, 0, 0)
        self.linkRowLayout.setSpacing(5)
        self.linkRowLayout.setObjectName("linkRowLayout")
        self.PlaylistLink = QtWidgets.QLineEdit(self.linkRow)
        self.PlaylistLink.setFixedHeight(40)
        font = QtGui.QFont()
        font.setFamily("Arial")
        font.setPixelSize(15)
        font.setKerning(False)
        self.PlaylistLink.setFont(font)
        self.PlaylistLink.setMouseTracking(False)
        self.PlaylistLink.setAcceptDrops(False)
        self.PlaylistLink.setWhatsThis("Enter Spotify playlist Link")
        self.PlaylistLink.setStyleSheet("")
        self.PlaylistLink.setText("")
        self.PlaylistLink.setAlignment(QtCore.Qt.AlignmentFlag.AlignLeading|QtCore.Qt.AlignmentFlag.AlignLeft|QtCore.Qt.AlignmentFlag.AlignVCenter)
        self.PlaylistLink.setClearButtonEnabled(True)
        self.PlaylistLink.setObjectName("PlaylistLink")
        self.linkRowLayout.addWidget(self.PlaylistLink)
        self.DownloadBtn = QtWidgets.QPushButton(self.linkRow)
        self.DownloadBtn.setFixedHeight(30)
        # macos reserves room above a push button, which pushed the link field out of the row
        self.DownloadBtn.setAttribute(QtCore.Qt.WidgetAttribute.WA_LayoutUsesWidgetRect)
        font = QtGui.QFont()
        font.setFamily("Arial")
        font.setPixelSize(13)
        font.setBold(True)
        self.DownloadBtn.setFont(font)
        self.DownloadBtn.setObjectName("DownloadBtn")
        self.linkRowLayout.addWidget(self.DownloadBtn)
        self.AlbumName = ElidedLabel(ui_font(13), self.frame)
        self.AlbumName.setGeometry(QtCore.QRect(20, 115, 280, 25))
        self.AlbumName.setObjectName("AlbumName")
        self.author = QtWidgets.QLabel(self.frame)
        self.author.setGeometry(QtCore.QRect(30, 38, 260, 20))
        font = QtGui.QFont()
        font.setFamily("Arial")
        font.setPixelSize(11)
        self.author.setFont(font)
        self.author.setObjectName("author")
        self.MainSongName = ElidedLabel(ui_font(15), self.frame)
        self.MainSongName.setGeometry(QtCore.QRect(20, 175, 280, 37))
        self.MainSongName.setAlignment(QtCore.Qt.AlignmentFlag.AlignCenter)
        self.MainSongName.setObjectName("MainSongName")
        self.horizontalLayoutWidget_3 = QtWidgets.QWidget(self.frame)
        # the status row runs down to just above the progress line, so a long message wraps
        self.horizontalLayoutWidget_3.setGeometry(QtCore.QRect(20, 280, 280, 122))
        self.horizontalLayoutWidget_3.setObjectName("horizontalLayoutWidget_3")
        self.horizontalLayout_3 = QtWidgets.QHBoxLayout(self.horizontalLayoutWidget_3)
        self.horizontalLayout_3.setContentsMargins(0, 0, 0, 0)
        self.horizontalLayout_3.setSpacing(5)
        self.horizontalLayout_3.setObjectName("horizontalLayout_3")
        self.label_7 = QtWidgets.QLabel(self.horizontalLayoutWidget_3)
        font = QtGui.QFont()
        font.setFamily("Arial")
        font.setPixelSize(15)
        self.label_7.setFont(font)
        self.label_7.setObjectName("label_7")
        self.label_7.setFixedHeight(27)
        self.horizontalLayout_3.addWidget(self.label_7, 0, QtCore.Qt.AlignmentFlag.AlignTop)
        self.statusMsg = WrappedLabel(ui_font(13), 27, self.horizontalLayoutWidget_3)
        self.statusMsg.setObjectName("statusMsg")
        self.horizontalLayout_3.addWidget(self.statusMsg)
        self.PlaylistMsg_2 = QtWidgets.QLabel(self.frame)
        self.PlaylistMsg_2.setGeometry(QtCore.QRect(20, 145, 280, 25))
        font = QtGui.QFont()
        font.setFamily("Arial")
        font.setPixelSize(13)
        self.PlaylistMsg_2.setFont(font)
        self.PlaylistMsg_2.setWordWrap(True)
        self.PlaylistMsg_2.setObjectName("PlaylistMsg_2")
        self.Select_Home = QtWidgets.QPushButton(self.frame)
        self.Select_Home.setGeometry(QtCore.QRect(20, 420, 280, 25))
        sizePolicy = QtWidgets.QSizePolicy(QtWidgets.QSizePolicy.Policy.Minimum, QtWidgets.QSizePolicy.Policy.Fixed)
        sizePolicy.setHorizontalStretch(0)
        sizePolicy.setVerticalStretch(0)
        sizePolicy.setHeightForWidth(self.Select_Home.sizePolicy().hasHeightForWidth())
        self.Select_Home.setSizePolicy(sizePolicy)
        font = QtGui.QFont()
        font.setFamily("Arial")
        font.setPixelSize(15)
        self.Select_Home.setFont(font)
        self.Select_Home.setFocusPolicy(QtCore.Qt.FocusPolicy.StrongFocus)
        self.Select_Home.setObjectName("Select_Home")
        self.version = QtWidgets.QLabel(self.frame)
        self.version.setGeometry(QtCore.QRect(10, 10, 50, 20))
        font = QtGui.QFont()
        font.setFamily("Arial")
        font.setPixelSize(12)
        self.version.setFont(font)
        self.version.setObjectName("version")
        self.horizontalLayoutWidget_4 = QtWidgets.QWidget(self.frame)
        self.horizontalLayoutWidget_4.setGeometry(QtCore.QRect(20, 250, 280, 27))
        self.horizontalLayoutWidget_4.setObjectName("horizontalLayoutWidget_4")
        self.counterBox = QtWidgets.QHBoxLayout(self.horizontalLayoutWidget_4)
        self.counterBox.setContentsMargins(0, 0, 0, 0)
        self.counterBox.setSpacing(5)
        self.counterBox.setObjectName("counterBox")
        self.label_10 = QtWidgets.QLabel(self.horizontalLayoutWidget_4)
        font = QtGui.QFont()
        font.setFamily("Arial")
        font.setPixelSize(15)
        self.label_10.setFont(font)
        self.label_10.setObjectName("label_10")
        self.counterBox.addWidget(self.label_10)
        self.CounterLabel = ElidedLabel(ui_font(13), self.horizontalLayoutWidget_4)
        self.CounterLabel.setObjectName("CounterLabel")
        self.counterBox.addWidget(self.CounterLabel)
        self.horizontalLayoutWidget_5 = QtWidgets.QWidget(self.frame)
        self.horizontalLayoutWidget_5.setGeometry(QtCore.QRect(17, 220, 283, 27))
        self.horizontalLayoutWidget_5.setObjectName("horizontalLayoutWidget_5")
        self.Options = QtWidgets.QHBoxLayout(self.horizontalLayoutWidget_5)
        self.Options.setContentsMargins(0, 0, 0, 0)
        self.Options.setSpacing(20)
        self.Options.setObjectName("Options")
        self.showPreviewCheck = CheckBox(self.horizontalLayoutWidget_5)
        font = QtGui.QFont()
        font.setFamily("Arial")
        font.setPixelSize(13)
        self.showPreviewCheck.setFont(font)
        self.showPreviewCheck.setObjectName("showPreviewCheck")
        self.Options.addWidget(self.showPreviewCheck)
        self.AddMetaDataCheck = CheckBox(self.horizontalLayoutWidget_5)
        font = QtGui.QFont()
        font.setFamily("Arial")
        font.setPixelSize(13)
        self.AddMetaDataCheck.setFont(font)
        self.AddMetaDataCheck.setObjectName("AddMetaDataCheck")
        self.Options.addWidget(self.AddMetaDataCheck)
        self.SongDownloadprogress = ProgressLine(self.frame)
        self.SongDownloadprogress.setGeometry(QtCore.QRect(20, 410, 280, 4))
        self.SongDownloadprogress.setObjectName("SongDownloadprogress")
        MainWindow.setCentralWidget(self.centralwidget)

        self.retranslateUi(MainWindow)
        # one measured width for both row labels: a fixed box clips where linux swaps the font
        width = max(self.label_7.sizeHint().width(), self.label_10.sizeHint().width())
        self.label_7.setFixedWidth(width)
        self.label_10.setFixedWidth(width)
        # the button is as wide as its word needs in this platform's font; the link field takes the rest
        word = self.DownloadBtn.fontMetrics().horizontalAdvance(self.DownloadBtn.text())
        self.DownloadBtn.setFixedWidth(max(75, word + 12))
        QtCore.QMetaObject.connectSlotsByName(MainWindow)

    def retranslateUi(self, MainWindow):
        _translate = QtCore.QCoreApplication.translate
        MainWindow.setWindowTitle(_translate("MainWindow", "Sunnify"))
        self.title.setText(_translate("MainWindow", "Sunnify"))
        self.Closed.setText(_translate("MainWindow", "X"))
        self.DownloadBtn.setText(_translate("MainWindow", "Download"))
        self.PlaylistLink.setPlaceholderText(_translate("MainWindow", "Paste Spotify URL"))
        self.AlbumName.setText(_translate("MainWindow", "Playlist Name :"))
        self.author.setText(_translate("MainWindow", "(Spotify Downloader) Created By Sunny Patel"))
        self.label_7.setText(_translate("MainWindow", "Status   :"))
        self.PlaylistMsg_2.setText(_translate("MainWindow", "Spotify Song Name :"))
        self.Select_Home.setText(_translate("MainWindow", "Follow me on Linkedin"))
        self.version.setText(_translate("MainWindow", "V2.10.0"))
        # the box is 50 px: a longer version in a wider fallback font needs more
        self.version.setMinimumWidth(self.version.sizeHint().width())
        self.label_10.setText(_translate("MainWindow", "Counter :"))
        self.CounterLabel.setText(_translate("MainWindow", "Songs downloaded 0"))
        self.showPreviewCheck.setText(_translate("MainWindow", "Show Preview"))
        self.AddMetaDataCheck.setText(_translate("MainWindow", "Add Meta Tags"))
