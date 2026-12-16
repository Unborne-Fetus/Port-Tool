/* Narrow PS1 peripheral harness for a native authored frame proof. */
#include <stdint.h>

struct ps1_demo {
    uint32_t pixel[16][16];
    uint32_t color, point;
    unsigned gp0_phase, pad_phase;
    uint16_t buttons;
    uint8_t pad_result;
    unsigned selected, awaiting;
};

int ps1_read(void *opaque, uint32_t address, unsigned width, uint32_t *out) {
    struct ps1_demo *s = opaque;
    if (address != UINT32_C(0x1f801040) || width != 1 || !s->awaiting)
        return 0;
    *out = s->pad_result;
    s->awaiting = 0;
    return 1;
}

static int coord(uint32_t v) {
    int x = (int)(v & 2047);
    return x >= 1024 ? x - 2048 : x;
}

int ps1_write(void *opaque, uint32_t address, unsigned width, uint32_t value) {
    struct ps1_demo *s = opaque;
    if (address == UINT32_C(0x1f80104a) && width == 2) {
        if (value != 0 && value != 3)
            return 0;
        s->selected = value != 0;
        s->awaiting = s->pad_phase = 0;
        return 1;
    }
    if (address == UINT32_C(0x1f801040) && width == 1) {
        unsigned phase = s->pad_phase;
        const uint8_t command[5] = {1, 0x42, 0, 0, 0};
        const uint8_t reply[5] = {0xff, 0x41, 0x5a, (uint8_t)s->buttons, (uint8_t)(s->buttons >> 8)};
        if (!s->selected || s->awaiting || phase >= 5 || value != command[phase])
            return 0;
        s->pad_result = reply[phase];
        s->awaiting = 1;
        s->pad_phase++;
        return 1;
    }
    if (address != UINT32_C(0x1f801810) || width != 4)
        return 0;
    if (s->gp0_phase == 0) {
        if (value >> 24 != 0x60)
            return 0;
        s->color = value & UINT32_C(0xffffff);
    } else if (s->gp0_phase == 1) {
        s->point = value;
    } else {
        int x = coord(s->point), y = coord(s->point >> 16);
        int w = value & 1023, h = (value >> 16) & 511;
        for (int yy = 0; yy < 16; ++yy)
            for (int xx = 0; xx < 16; ++xx)
                if (xx >= x && xx < x+w && yy >= y && yy < y+h)
                    s->pixel[yy][xx] = s->color;
    }
    s->gp0_phase = (s->gp0_phase + 1) % 3;
    return 1;
}
