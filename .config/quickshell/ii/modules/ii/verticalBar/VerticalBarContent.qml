import QtQuick
import QtQuick.Layouts
import Quickshell
import Quickshell.Hyprland
import Quickshell.Widgets
import Quickshell.Bluetooth
import Quickshell.Services.UPower
import qs
import qs.services
import qs.modules.common
import qs.modules.common.widgets
import qs.modules.common.functions
import qs.modules.ii.bar as Bar

Item { // Bar content region
    id: root

    property var screen: root.QsWindow.window?.screen
    property var brightnessMonitor: Brightness.getMonitorForScreen(screen)
    property var openAppMenu: null

    component HorizontalBarSeparator: Rectangle {
        Layout.leftMargin: Appearance.sizes.baseBarHeight / 3
        Layout.rightMargin: Appearance.sizes.baseBarHeight / 3
        Layout.fillWidth: true
        implicitHeight: 1
        color: Appearance.colors.colOutlineVariant
    }

    // Background shadow
    Loader {
        active: Config.options.bar.showBackground && Config.options.bar.cornerStyle === 1
        anchors.fill: barBackground
        sourceComponent: StyledRectangularShadow {
            anchors.fill: undefined // The loader's anchors act on this, and this should not have any anchor
            target: barBackground
        }
    }
    // Background
    Rectangle {
        id: barBackground
        anchors {
            fill: parent
            margins: Config.options.bar.cornerStyle === 1 ? (Appearance.sizes.hyprlandGapsOut) : 0 // idk why but +1 is needed
        }
        color: Config.options.bar.showBackground ? Appearance.colors.colLayer0 : "transparent"
        radius: Config.options.bar.cornerStyle === 1 ? Appearance.rounding.windowRounding : 0
        border.width: Config.options.bar.cornerStyle === 1 ? 1 : 0
        border.color: Appearance.colors.colLayer0Border
    }

    FocusedScrollMouseArea { // Top section | scroll to change brightness
        id: barTopSectionMouseArea
        anchors.top: parent.top
        implicitHeight: topSectionColumnLayout.implicitHeight
        implicitWidth: Appearance.sizes.baseVerticalBarWidth
        height: (root.height - middleSection.height) / 2
        width: Appearance.sizes.verticalBarWidth

        onScrollDown: Brightness.decreaseBrightness()
        onScrollUp: Brightness.increaseBrightness()
        onMovedAway: GlobalStates.osdBrightnessOpen = false

        ColumnLayout { // Content
            id: topSectionColumnLayout
            anchors.fill: parent
            spacing: 10

            Bar.LeftSidebarButton { // Left sidebar button
                Layout.alignment: Qt.AlignHCenter
                Layout.topMargin: (Appearance.sizes.baseVerticalBarWidth - implicitWidth) / 2 + Appearance.sizes.hyprlandGapsOut
                colBackground: barTopSectionMouseArea.hovered ? Appearance.colors.colLayer1Hover : ColorUtils.transparentize(Appearance.colors.colLayer1Hover, 1)
            }

            ColumnLayout {
                Layout.alignment: Qt.AlignHCenter
                Layout.topMargin: 4
                spacing: 4

                RippleButton {
                    Layout.alignment: Qt.AlignHCenter
                    implicitWidth: 38
                    implicitHeight: 38
                    buttonRadius: Appearance.rounding.normal
                    colBackgroundHover: Appearance.colors.colLayer1Hover
                    colRipple: Appearance.colors.colLayer1Active
                    colBackground: ColorUtils.transparentize(Appearance.colors.colLayer1Hover, 1)
                    onClicked: GlobalStates.overviewOpen = !GlobalStates.overviewOpen

                    contentItem: MaterialSymbol {
                        anchors.centerIn: parent
                        text: "apps"
                        iconSize: 24
                        color: Appearance.colors.colOnLayer0
                    }
                }

                Repeater {
                    model: TaskbarApps.apps.filter(app => app.appId !== "SEPARATOR")

                    RippleButton {
                        id: appButton
                        required property var modelData
                        property var desktopEntry: DesktopEntries.heuristicLookup(modelData.appId)
                        readonly property bool hasWindows: modelData.toplevels.length > 0
                        readonly property bool active: modelData.toplevels.some(window => window.activated)

                        Connections {
                            target: DesktopEntries
                            function onApplicationsChanged() {
                                appButton.desktopEntry = DesktopEntries.heuristicLookup(appButton.modelData.appId)
                            }
                        }

                        Layout.alignment: Qt.AlignHCenter
                        implicitWidth: 46
                        implicitHeight: 38
                        buttonRadius: Appearance.rounding.normal
                        colBackgroundHover: Appearance.colors.colLayer1Hover
                        colRipple: Appearance.colors.colLayer1Active
                        colBackground: ColorUtils.transparentize(Appearance.colors.colLayer1Hover, 1)

                        onClicked: {
                            const windows = modelData.toplevels;
                            if (windows.length > 0) {
                                const activeWindow = windows.find(window => window.activated);
                                (activeWindow ?? windows[0]).activate();
                            } else {
                                desktopEntry?.execute();
                            }
                        }
                        altAction: () => root.openAppMenu = appButton

                        contentItem: Item {
                            IconImage {
                                id: appIcon
                                anchors.centerIn: parent
                                source: Quickshell.iconPath(AppSearch.guessIcon(appButton.modelData.appId), "image-missing")
                                implicitSize: 24
                            }

                            Rectangle {
                                anchors.left: appIcon.right
                                anchors.leftMargin: 3
                                anchors.verticalCenter: appIcon.verticalCenter
                                width: 7
                                height: 7
                                radius: width / 2
                                visible: appButton.hasWindows
                                color: Appearance.colors.colPrimary
                                border.width: 1
                                border.color: Appearance.colors.colLayer0
                            }
                        }

                        Loader {
                            active: root.openAppMenu === appButton
                            sourceComponent: PopupWindow {
                            id: appContextPopup
                            visible: true
                            color: "transparent"
                            implicitWidth: 256
                            implicitHeight: menuLayout.implicitHeight + 20

                            anchor {
                                window: appButton.QsWindow.window
                                item: appButton
                                adjustment: PopupAdjustment.SlideX | PopupAdjustment.SlideY
                                gravity: Edges.Right
                                edges: Edges.Right
                            }

                            HyprlandFocusGrab {
                                active: appContextPopup.visible
                                windows: [appContextPopup]
                                onCleared: {
                                    if (root.openAppMenu === appButton)
                                        root.openAppMenu = null;
                                }
                            }

                            StyledRectangularShadow {
                                target: menuCard
                            }

                            Rectangle {
                                id: menuCard
                                anchors.fill: parent
                                anchors.margins: 4
                                color: Appearance.m3colors.m3surfaceContainer
                                border.width: 1
                                border.color: Appearance.colors.colLayer0Border
                                radius: Appearance.rounding.large

                                ColumnLayout {
                                    id: menuLayout
                                    anchors.fill: parent
                                    anchors.margins: 8
                                    spacing: 4

                                    RowLayout {
                                        Layout.fillWidth: true
                                        Layout.leftMargin: 4
                                        Layout.rightMargin: 4
                                        Layout.topMargin: 2
                                        Layout.bottomMargin: 4
                                        spacing: 10

                                        IconImage {
                                            source: Quickshell.iconPath(AppSearch.guessIcon(appButton.modelData.appId), "image-missing")
                                            implicitSize: 24
                                        }

                                        ColumnLayout {
                                            Layout.fillWidth: true
                                            spacing: 2

                                            StyledText {
                                                Layout.fillWidth: true
                                                text: appButton.desktopEntry?.name ?? appButton.modelData.appId
                                                font.pixelSize: Appearance.font.pixelSize.normal
                                                font.weight: Font.DemiBold
                                                wrapMode: Text.Wrap
                                            }

                                            StyledText {
                                                Layout.fillWidth: true
                                                text: appButton.hasWindows ? Translation.tr("Running") : Translation.tr("Not running")
                                                color: Appearance.colors.colSubtext
                                                font.pixelSize: Appearance.font.pixelSize.small
                                            }
                                        }
                                    }

                                    Rectangle {
                                        Layout.fillWidth: true
                                        Layout.leftMargin: 4
                                        Layout.rightMargin: 4
                                        implicitHeight: 1
                                        color: Appearance.colors.colOutlineVariant
                                    }

                                    RippleButton {
                                        visible: appButton.hasWindows && appButton.desktopEntry !== null
                                        Layout.fillWidth: true
                                        implicitHeight: 40
                                        buttonRadius: Appearance.rounding.normal
                                        colBackground: ColorUtils.transparentize(Appearance.colors.colLayer1Hover, 1)
                                        colBackgroundHover: Appearance.colors.colLayer1Hover
                                        colRipple: Appearance.colors.colLayer1Active
                                        onClicked: {
                                            root.openAppMenu = null;
                                            const actions = appButton.desktopEntry?.actions ?? [];
                                            const newWindowAction = actions.find(action => String(action.name).toLowerCase() === "new window");
                                            if (newWindowAction)
                                                newWindowAction.execute();
                                            else
                                                appButton.desktopEntry?.execute();
                                        }

                                        contentItem: RowLayout {
                                            anchors.fill: parent
                                            anchors.leftMargin: 10
                                            anchors.rightMargin: 10
                                            spacing: 10

                                            MaterialSymbol {
                                                text: "add"
                                                iconSize: 20
                                                color: Appearance.m3colors.m3onSurface
                                            }

                                            StyledText {
                                                Layout.fillWidth: true
                                                text: Translation.tr("Open another window")
                                                font.pixelSize: Appearance.font.pixelSize.normal
                                                color: Appearance.m3colors.m3onSurface
                                                wrapMode: Text.NoWrap
                                            }
                                        }
                                    }

                                    RippleButton {
                                        id: closeAppAction
                                        visible: appButton.hasWindows
                                        Layout.fillWidth: true
                                        implicitHeight: 40
                                        buttonRadius: Appearance.rounding.normal
                                        colBackground: ColorUtils.transparentize(Appearance.colors.colLayer1Hover, 1)
                                        colBackgroundHover: Appearance.colors.colLayer1Hover
                                        colRipple: Appearance.colors.colLayer1Active
                                        onClicked: {
                                            root.openAppMenu = null;
                                            for (const window of appButton.modelData.toplevels)
                                                window.close();
                                        }

                                        contentItem: RowLayout {
                                            anchors.fill: parent
                                            anchors.leftMargin: 10
                                            anchors.rightMargin: 10
                                            spacing: 10

                                            MaterialSymbol {
                                                text: "close"
                                                iconSize: 20
                                                color: Appearance.m3colors.m3onSurface
                                            }

                                            StyledText {
                                                Layout.fillWidth: true
                                                text: Translation.tr(appButton.modelData.toplevels.length > 1 ? "Close all windows" : "Close window")
                                                font.pixelSize: Appearance.font.pixelSize.normal
                                                color: Appearance.m3colors.m3onSurface
                                                wrapMode: Text.NoWrap
                                            }
                                        }
                                    }

                                    RippleButton {
                                        Layout.fillWidth: true
                                        implicitHeight: 40
                                        buttonRadius: Appearance.rounding.normal
                                        colBackground: ColorUtils.transparentize(Appearance.colors.colLayer1Hover, 1)
                                        colBackgroundHover: Appearance.colors.colLayer1Hover
                                        colRipple: Appearance.colors.colLayer1Active
                                        onClicked: {
                                            root.openAppMenu = null;
                                            TaskbarApps.togglePin(appButton.modelData.appId);
                                        }

                                        contentItem: RowLayout {
                                            anchors.fill: parent
                                            anchors.leftMargin: 10
                                            anchors.rightMargin: 10
                                            spacing: 10

                                            MaterialSymbol {
                                                text: "push_pin"
                                                iconSize: 20
                                                color: Appearance.m3colors.m3onSurface
                                            }

                                            StyledText {
                                                Layout.fillWidth: true
                                                text: Translation.tr(appButton.modelData.pinned ? "Unpin from sidebar" : "Pin to sidebar")
                                                font.pixelSize: Appearance.font.pixelSize.normal
                                                color: Appearance.m3colors.m3onSurface
                                                wrapMode: Text.NoWrap
                                            }
                                        }
                                    }
                                }
                            }
                            }
                        }
                    }
                }
            }

            Item {
                Layout.fillHeight: true
            }
            
        }
    }

    Column { // Middle section
        id: middleSection
        anchors.centerIn: parent
        spacing: 4

        Bar.BarGroup {
            vertical: true
            padding: 8
            Resources {
                Layout.fillWidth: true
                Layout.fillHeight: false
            }
            
            HorizontalBarSeparator {}

            VerticalMedia {
                Layout.fillWidth: true
                Layout.fillHeight: false
            }
        }

        HorizontalBarSeparator {
            visible: Config.options?.bar.borderless
        }

        Bar.BarGroup {
            id: middleCenterGroup
            vertical: true
            padding: 6

            Bar.Workspaces {
                id: workspacesWidget
                vertical: true
                MouseArea {
                    // Right-click to toggle overview
                    anchors.fill: parent
                    acceptedButtons: Qt.RightButton

                    onPressed: event => {
                        if (event.button === Qt.RightButton) {
                            GlobalStates.overviewOpen = !GlobalStates.overviewOpen;
                        }
                    }
                }
            }
        }

        HorizontalBarSeparator {
            visible: Config.options?.bar.borderless
        }

        Bar.BarGroup {
            vertical: true
            padding: 8
            
            VerticalClockWidget {
                Layout.fillWidth: true
                Layout.fillHeight: false
            }

            HorizontalBarSeparator {
                visible: Battery.available
            }

            BatteryIndicator {
                visible: Battery.available
                Layout.fillWidth: true
                Layout.fillHeight: false
            }
            
        }
    }

    FocusedScrollMouseArea { // Bottom section | scroll to change volume
        id: barBottomSectionMouseArea

        anchors {
            left: parent.left
            right: parent.right
            bottom: parent.bottom
        }
        implicitWidth: Appearance.sizes.baseVerticalBarWidth
        implicitHeight: bottomSectionColumnLayout.implicitHeight
        
        onScrollDown: Audio.decrementVolume();
        onScrollUp: Audio.incrementVolume();
        onMovedAway: GlobalStates.osdVolumeOpen = false;

        ColumnLayout {
            id: bottomSectionColumnLayout
            anchors.fill: parent
            spacing: 4

            Item { 
                Layout.fillWidth: true
                Layout.fillHeight: true 
            }

            Bar.SysTray {
                vertical: true
                Layout.fillWidth: true
                Layout.fillHeight: false
                invertSide: Config?.options.bar.bottom
            }

            RippleButton { // Right sidebar button
                id: rightSidebarButton

                Layout.alignment: Qt.AlignBottom | Qt.AlignHCenter
                Layout.bottomMargin: Appearance.rounding.screenRounding
                Layout.fillHeight: false

                implicitHeight: indicatorsColumnLayout.implicitHeight + 4 * 2
                implicitWidth: indicatorsColumnLayout.implicitWidth + 6 * 2

                buttonRadius: Appearance.rounding.full
                colBackground: barBottomSectionMouseArea.hovered ? Appearance.colors.colLayer1Hover : ColorUtils.transparentize(Appearance.colors.colLayer1Hover, 1)
                colBackgroundHover: Appearance.colors.colLayer1Hover
                colRipple: Appearance.colors.colLayer1Active
                colBackgroundToggled: Appearance.colors.colSecondaryContainer
                colBackgroundToggledHover: Appearance.colors.colSecondaryContainerHover
                colRippleToggled: Appearance.colors.colSecondaryContainerActive
                toggled: GlobalStates.sidebarLeftOpen
                property color colText: toggled ? Appearance.m3colors.m3onSecondaryContainer : Appearance.colors.colOnLayer0

                Behavior on colText {
                    animation: Appearance.animation.elementMoveFast.colorAnimation.createObject(this)
                }

                onPressed: {
                    GlobalStates.sidebarLeftOpen = !GlobalStates.sidebarLeftOpen;
                }

                ColumnLayout {
                    id: indicatorsColumnLayout
                    anchors.centerIn: parent
                    property real realSpacing: 6
                    spacing: 0

                    Revealer {
                        vertical: true
                        reveal: Audio.sink?.audio?.muted ?? false
                        Layout.fillWidth: true
                        Layout.bottomMargin: reveal ? indicatorsColumnLayout.realSpacing : 0
                        Behavior on Layout.bottomMargin {
                            animation: Appearance.animation.elementMoveFast.numberAnimation.createObject(this)
                        }
                        MaterialSymbol {
                            text: "volume_off"
                            iconSize: Appearance.font.pixelSize.larger
                            color: rightSidebarButton.colText
                        }
                    }
                    Revealer {
                        vertical: true
                        reveal: Audio.source?.audio?.muted ?? false
                        Layout.fillWidth: true
                        Layout.bottomMargin: reveal ? indicatorsColumnLayout.realSpacing : 0
                        Behavior on Layout.topMargin {
                            animation: Appearance.animation.elementMoveFast.numberAnimation.createObject(this)
                        }
                        MaterialSymbol {
                            text: "mic_off"
                            iconSize: Appearance.font.pixelSize.larger
                            color: rightSidebarButton.colText
                        }
                    }
                    Bar.HyprlandXkbIndicator {
                        vertical: true
                        Layout.alignment: Qt.AlignHCenter
                        Layout.bottomMargin: indicatorsColumnLayout.realSpacing
                        color: rightSidebarButton.colText
                    }
                    Revealer {
                        vertical: true
                        reveal: Notifications.silent || Notifications.unread > 0
                        Layout.fillWidth: true
                        Layout.bottomMargin: reveal ? indicatorsColumnLayout.realSpacing : 0
                        implicitHeight: reveal ? notificationUnreadCount.implicitHeight : 0
                        implicitWidth: reveal ? notificationUnreadCount.implicitWidth : 0
                        Behavior on Layout.bottomMargin {
                            animation: Appearance.animation.elementMoveFast.numberAnimation.createObject(this)
                        }
                        Bar.NotificationUnreadCount {
                            id: notificationUnreadCount
                        }
                    }
                    MaterialSymbol {
                        text: Network.materialSymbol
                        iconSize: Appearance.font.pixelSize.larger
                        color: rightSidebarButton.colText
                    }
                    MaterialSymbol {
                        Layout.topMargin: indicatorsColumnLayout.realSpacing
                        visible: BluetoothStatus.available
                        text: BluetoothStatus.connected ? "bluetooth_connected" : BluetoothStatus.enabled ? "bluetooth" : "bluetooth_disabled"
                        iconSize: Appearance.font.pixelSize.larger
                        color: rightSidebarButton.colText
                    }
                }
            }
        }
    }
}
