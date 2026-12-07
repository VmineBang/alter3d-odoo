/* License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl-3.0). */

import {Component, onWillUnmount, useState} from "@odoo/owl";
import {_t} from "@web/core/l10n/translation";
import {registry} from "@web/core/registry";
import {standardFieldProps} from "@web/views/fields/standard_field_props";

export class AlterTiltedPhotoPreviewField extends Component {
    setup() {
        this.state = useState({
            hovered: false,
            modalOpen: false,
            failedThumbUrl: "",
            top: 0,
            left: 0,
            rx: 0,
            ry: 0,
            gx: 50,
            gy: 50,
        });
        this._hideTimer = null;

        onWillUnmount(() => {
            if (this._hideTimer) {
                window.clearTimeout(this._hideTimer);
            }
        });
    }

    get hasImage() {
        return Boolean(this.props.record?.data?.[this.props.name]);
    }

    get resModel() {
        return this.props.record?.resModel || "";
    }

    get resId() {
        return this.props.record?.resId || 0;
    }

    get captionText() {
        return this.props.record?.data?.display_name || this.props.record?.data?.name || _t("Preview");
    }

    get pillLabel() {
        return _t("Photo");
    }

    get noPhotoLabel() {
        return "—";
    }

    _inlineSafeBase64Url() {
        const raw = this.props.record?.data?.[this.props.name];
        if (typeof raw !== "string" || raw.length < 48 || /\s/.test(raw)) {
            return "";
        }
        if (raw.startsWith("iVBOR")) {
            return `data:image/png;base64,${raw}`;
        }
        if (raw.startsWith("/9j/")) {
            return `data:image/jpeg;base64,${raw}`;
        }
        if (raw.startsWith("UklGR")) {
            return `data:image/webp;base64,${raw}`;
        }
        if (raw.startsWith("R0lGOD")) {
            return `data:image/gif;base64,${raw}`;
        }
        return "";
    }

    get thumbUrl() {
        if (this.resModel && this.resId) {
            const field = this.props.name || "image_128";
            const ver = encodeURIComponent(String(this.props.record?.data?.write_date || this.resId));
            return `/web/image?model=${encodeURIComponent(this.resModel)}&id=${this.resId}&field=${encodeURIComponent(field)}&v=${ver}`;
        }
        return this._inlineSafeBase64Url();
    }

    get previewUrl() {
        if (this.resModel && this.resId) {
            const field = this.props.name === "image_128" ? "image_1920" : this.props.name;
            const ver = encodeURIComponent(String(this.props.record?.data?.write_date || this.resId));
            return `/web/image?model=${encodeURIComponent(this.resModel)}&id=${this.resId}&field=${encodeURIComponent(field)}&v=${ver}`;
        }
        return this._inlineSafeBase64Url();
    }

    get showThumbImg() {
        const url = this.thumbUrl;
        return Boolean(this.hasImage && url && this.state.failedThumbUrl !== url);
    }

    onThumbError() {
        this.state.failedThumbUrl = this.thumbUrl;
    }

    onMouseEnter(ev) {
        if (!this.hasImage) {
            return;
        }
        if (this._hideTimer) {
            window.clearTimeout(this._hideTimer);
            this._hideTimer = null;
        }
        const rect = ev.currentTarget.getBoundingClientRect();
        const cardW = 248;
        const cardH = 264;
        const vw = window.innerWidth || 1280;
        const vh = window.innerHeight || 800;

        let left = rect.right + 12;
        if (left + cardW > vw - 16) {
            left = Math.max(12, rect.left - cardW - 12);
        }
        let top = rect.top + rect.height / 2 - cardH / 2;
        if (top + cardH > vh - 16) {
            top = Math.max(12, vh - cardH - 16);
        }
        if (top < 12) {
            top = 12;
        }
        this.state.left = Math.round(left);
        this.state.top = Math.round(top);
        this.state.rx = 6;
        this.state.ry = -6;
        this.state.gx = 35;
        this.state.gy = 30;
        this.state.hovered = true;
    }

    onMouseMove(ev) {
        if (!this.state.hovered) {
            return;
        }
        const rect = ev.currentTarget.getBoundingClientRect();
        const px = Math.max(0, Math.min(1, (ev.clientX - rect.left) / Math.max(1, rect.width)));
        const py = Math.max(0, Math.min(1, (ev.clientY - rect.top) / Math.max(1, rect.height)));
        this.state.rx = Number(((0.5 - py) * 18).toFixed(2));
        this.state.ry = Number(((px - 0.5) * 18).toFixed(2));
        this.state.gx = Math.round(px * 100);
        this.state.gy = Math.round(py * 100);
    }

    onMouseLeave() {
        this._hideTimer = window.setTimeout(() => {
            this.state.hovered = false;
        }, 70);
    }

    onOpenModal(ev) {
        ev.stopPropagation();
        ev.preventDefault();
        if (this.hasImage) {
            this.state.hovered = false;
            this.state.modalOpen = true;
        }
    }

    onCloseModal(ev) {
        if (ev) {
            ev.stopPropagation();
        }
        this.state.modalOpen = false;
    }

    get tiltStyle() {
        return `top:${this.state.top}px;left:${this.state.left}px;`;
    }

    get cardTransformStyle() {
        return `transform:perspective(720px) rotateX(${this.state.rx}deg) rotateY(${this.state.ry}deg) scale(1.03);`;
    }

    get glareStyle() {
        return `background:radial-gradient(circle at ${this.state.gx}% ${this.state.gy}%, rgba(255,255,255,0.34), rgba(255,255,255,0) 62%);`;
    }
}

AlterTiltedPhotoPreviewField.template = "alter3d_workspace_ui.TiltedPhotoPreviewField";
AlterTiltedPhotoPreviewField.props = {...standardFieldProps};

registry.category("fields").add("alter_hover_preview", {
    component: AlterTiltedPhotoPreviewField,
    supportedTypes: ["binary"],
});
