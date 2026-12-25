#pragma once

/*
 * Local display-main hooks. Call only from zmk_display_work_q(), after the
 * corresponding display_blanking_on/off operation has succeeded.
 */
void cornix_display_pause_updates(void);
void cornix_display_resume_updates(void);
