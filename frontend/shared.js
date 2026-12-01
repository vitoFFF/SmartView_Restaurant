(function (global) {
  'use strict';

  var I18N = {
    ge: {
      brand_sub: 'სივრცითი ინტელექტი',
      nav_dashboard: 'მართვის პანელი',
      nav_calibration: 'ზონების კალიბრაცია',
      nav_analytics: 'ანალიტიკა',
      nav_settings: 'პარამეტრები',
      nav_waiter: 'მიმტანის აპი',
      rail_live: 'დარბაზი',
      rail_zones: 'ზონები',
      rail_reports: 'ანგარიში',
      rail_waiter: 'მიმტანი',
      rail_settings: 'პარამეტრი',
      rail_link: 'კავშირი',
      confirm_delete_table: 'წავშალოთ მაგიდა?',
      save_failed: 'შენახვა ვერ მოხერხდა. ცვლილებები სერვერზე არ ჩაიწერა. სცადეთ „ყველა ცვლილების შენახვა“.',

      kpi_occupancy: 'დაკავებულობა',
      kpi_occupancy_sub: '{n} / {m} მაგიდა',
      kpi_guests: 'დამჯდარი სტუმრები',
      kpi_guests_sub: '{n} / {m} ადგილზე',
      kpi_alerts: 'სერვისის ყურადღება',
      kpi_alerts_sub: 'გამოძახება ან SLA',
      kpi_clean: 'დასასუფთავებელი',
      kpi_clean_sub: 'ელოდება მომზადებას',
      kpi_next_table: 'შემდეგი თავისუფალი',
      kpi_next_sub: 'უგრძელესი ვიზიტი',
      kpi_next_none: 'არცერთი',

      room_title: 'მთავარი დარბაზი',
      android_cam_label: '📱 Android კამერა',
      android_cam_connect: 'ჩართვა',
      view_matrix: '🌐 მთელი დარბაზი',
      view_live: 'ცოცხალი ხედი',
      view_floorplan: '2D გეგმა',
      filter_all: 'ყველა',
      filter_attention: '⚠ ყურადღება',
      calib_camera_label: 'კამერა:',
      cam_switcher_label: 'კამერები / ოთახები',
      matrix_single_banner: 'ჩართულია 1 კამერის რეჟიმი — სხვა არხები დაპაუზებულია',
      matrix_enable_multi: 'ყველა კამერის ჩართვა',
      cam_paused: 'პაუზა',
      cam_offline: 'გათიშული',
      cam_live: 'ცოცხალი',
      filter_this_cam: '🎯 ამ კამერის',
      auto_focus_single: 'ჭკვიანი ფოკუსი: ცოცხალ ხედში მხოლოდ 1 კამერა',
      auto_focus_single_desc: 'ცოცხალ ხედში პაუზდება სხვა არხები CPU/GPU დაზოგვისთვის; მატრიცაში ყველა ირთვება',
      mode_pill_single: '1 არხი · ფოკუსი',
      mode_pill_multi: '{n} არხი · მულტი',
      privacy_on: 'კონფიდენციალურობა: ჩართული',
      privacy_off: 'კონფიდენციალურობა',
      trackers_btn: 'ჩარჩოები',
      trackers_toggle: 'სტუმრების და მიმტანების ჩარჩოები',
      trackers_toggle_desc: 'მინიმალისტური ვექტორული კუთხეები და პერსონალის ტეგები',
      diagnostics_tip: 'დიაგნოსტიკა (Shift+D)',
      fullscreen: 'სრული ეკრანი',

      sidetab_tables: 'მაგიდები',
      sidetab_events: 'აქტივობა',
      goto_calibration: 'კალიბრაცია →',
      reset_live_btn: 'განულება',
      reset_live_tip: 'ცოცხალი მონაცემების განულება',
      reset_history_btn: 'ისტორიის გასუფთავება',
      reset_history_confirm: 'წავშალოთ დაგროვილი ანალიტიკის ისტორია?',
      capacity_any_hint: 'აირჩიეთ ან ჩაწერეთ სკამების რაოდენობა',
      seats_unit: 'ადგილი',
      iou_opt_hint: 'IoU / NMS (ოპტიმალური: 0.50)',
      event_placeholder: 'სისტემა მზად არის. რეალურ დროში მონიტორინგი მიმდინარეობს...',
      act_filter_all: 'ყველა',
      act_filter_waiter: '📱 მიმტანის სიგნალები',
      act_waiter_synced: 'Waiter App სინქრონიზებულია',
      act_badge_waiter_app: '📱 → Waiter App',
      act_t_seated: 'სტუმრები დასხდნენ',
      act_t_late: 'დამატებითი სტუმარი',
      act_t_waiter: 'მიმტანი მოემსახურა',
      act_t_call: 'სტუმარი იძახებს მიმტანს',
      act_t_overdue: 'SLA ლიმიტი ამოიწურა',
      act_t_clean: 'საჭიროებს დასუფთავებას',
      act_t_cleaned: 'მაგიდა მზადაა',
      act_t_ack: 'შეტყობინება მიღებულია',
      act_t_reset: 'სისტემა განულდა',

      status_free: 'თავისუფალი',
      status_occupied: 'დაკავებული',
      status_call: '✋ იძახებს მიმტანს',
      status_seating: 'ჯდება...',
      status_alert: 'SLA გადაცილება',
      status_clean: 'დასასუფთავებელი',
      desc_free: 'მაგიდა მზადაა სტუმრებისთვის',
      desc_call: 'სტუმარი ითხოვს მომსახურებას',
      desc_seating: 'სტუმრები თავსდებიან მაგიდასთან',
      desc_alert: 'მიმტანი არ მოსულა (> {sec} წმ)',
      desc_occupied_waiter: 'მიმტანი მოემსახურა • სადილი მიმდინარეობს',
      desc_occupied_wait: 'ელოდება მიმტანის მისალმებას',
      desc_clean: 'სტუმრები წავიდნენ • საჭიროებს დასუფთავებას',
      seats_ratio: '{n} / {cap} ადგილი',
      waiter_checked: 'მიმტანი ✓',
      acknowledge_btn: 'მიღება ✓',
      mark_ready: 'მზადაა ✓',
      edit_zone: 'ზონის რედაქტირება',
      elapsed: 'დრო:',
      sla_progress: '{pct}% • {sec}წმ SLA',
      waiter_arrived: 'მომსახურება დადასტურდა',
      no_zones_title: 'მაგიდები ჯერ არ არის მონიშნული',
      config_wizard: 'ზონის დამატება',

      calib_title: '1-ნაბიჯიანი სმარტ კალიბრაცია',
      calib_hint: 'მონიშნეთ მხოლოდ მაგიდის ზედაპირი (მინ. 3 წერტილი) — სტუმრებისა და მიმტანის ზონები ავტომატურად შეიქმნება. წერტილების გასწორება შეგიძლიათ გადათრევით.',
      refresh_snapshot: 'კადრის განახლება',
      ring_mode_auto: 'ავტო რგოლები',
      ring_mode_surface: 'ზედაპირი',
      ring_mode_seating: 'დასაჯდომი',
      ring_mode_waiter: 'მიმტანი',
      table_name_label: 'მაგიდის სახელი',
      table_name_placeholder: 'მაგ., მაგიდა 1',
      station_label: 'სექცია / ზონა',
      capacity_label: 'ადგილები',
      seating_pad_label: 'დასაჯდომი რადიუსი',
      waiter_pad_label: 'მიმტანის ჰალო',
      zone_color_label: 'ფერი',
      save_table: 'მაგიდის შენახვა ✓',
      update_table: 'განახლება ✓',
      undo_point: 'წერტილის გაუქმება',
      clear: 'გასუფთავება',
      cancel_edit: 'გაუქმება',
      configured_tables: 'კონფიგურირებული მაგიდები',
      tables_count: '{n} მაგიდა',
      save_all_zones: 'ყველა ცვლილების შენახვა',
      zones_saved: 'ცვლილებები შენახულია',
      alert_min_points: 'მონიშნეთ მინიმუმ 3 წერტილი მაგიდის ზედაპირზე.',

      settings_title: 'რესტორნისა და სერვისის პარამეტრები',
      settings_subtitle: 'მარტივი ბიზნეს-პარამეტრები და პერსონალის ინტეგრაცია',
      op_mode_label: 'მუშაობის რეჟიმი',
      op_mode_single: '🎯 1 კამერა (სპონსორის დემო)',
      op_mode_single_desc: 'მაქსიმალური FPS — მუშაობს მხოლოდ 1 არჩეული კამერა',
      op_mode_multi: '🌐 მულტი-კამერა (ყველა არხი)',
      op_mode_multi_desc: 'ერთდროულად ამუშავებს cameras.json-ის ყველა ჩართულ არხს',
      op_mode_active_cam: 'აქტიური კამერა',
      gpu_perf_title: 'GPU და არხების ოპტიმიზაცია (GTX 1660 Ti)',
      gpu_profile_eco: '🔋 ეკო (6GB Safe)',
      gpu_profile_eco_desc: '5 FPS • 512px • იდლ დაზოგვა • 960px დეკოდი',
      gpu_profile_bal: '⚖️ ბალანსი (7 არხი)',
      gpu_profile_bal_desc: '7 FPS • 640px • ფოკუს ბუსტი • ბატჩ 7',
      gpu_profile_rush: '⚡ მაქს. სიზუსტე',
      gpu_profile_rush_desc: '10 FPS • 640px • ROI Crop • 2 FPS მატრიცა',
      gpu_target_fps: 'AI სიჩქარე / არხი',
      gpu_focus_boost: 'ფოკუსირებული კამერის ბუსტი',
      gpu_eco_idle: 'ცარიელი ოთახის დაზოგვა',
      gpu_motion_gate: 'მოძრაობის ფილტრი (Skip Static)',
      gpu_roi_crop: 'ROI ავტო-კროპი (მაგიდებზე)',
      gpu_imgsz: 'AI გარჩევადობა (imgsz)',
      gpu_batch: 'GPU ბატჩის ზომა',
      gpu_precision: 'სიზუსტე (Precision)',
      gpu_decode_cap: 'დეკოდის ლიმიტი',
      gpu_jpeg_q: 'JPEG ხარისხი',
      gpu_matrix_fps: 'მატრიცის განახლება',
      gpu_benchmark_btn: '⚡ FP16 vs FP32 ტესტი',
      gpu_trt_btn: 'TensorRT Export',
      channels_mgr_title: 'კამერების და არხების მართვა (7+ არხი)',
      channels_add_btn: '+ არხის დამატება',
      channels_save_btn: 'შენახვა',
      channels_preview_btn: 'კადრი',
      preset_label: 'დარბაზის პროფილი (1 დაჭერით)',
      preset_fine_dining: 'Fine Dining',
      preset_fine_dining_desc: 'მშვიდი ტემპი • 12წმ დაჯდომა • 0.6წმ მიმტანი',
      preset_bistro: 'ბისტრო / კაზუალური',
      preset_bistro_desc: 'ბალანსირებული • 10წმ დაჯდომა • 0.4წმ მიმტანი',
      preset_high_turnover: 'კაფე / სწრაფი ბრუნვა',
      preset_high_turnover_desc: 'სწრაფი რეაგირება • 6წმ დაჯდომა • 0.3წმ მიმტანი',
      sla_timer: 'მისალმების SLA ლიმიტი',
      gesture_toggle: 'ხელის აწევით გამოძახება',
      gesture_toggle_desc: 'ამოიცნობს სტუმრის ჟესტს მიმტანის დასაძახებლად',
      privacy_toggle: 'სტუმრების კონფიდენციალურობა (Blur)',
      privacy_toggle_desc: 'ბუნდოვანი სახეები ცოცხალ ვიდეო ნაკადზე',
      n8n_url_label: 'n8n / Telegram Webhook',
      n8n_test: 'შემოწმება',
      waiter_qr_title: 'მიმტანის მობილური აპი (/waiter)',
      waiter_qr_desc: 'დაასკანერეთ ტელეფონით რეალური დროის შეტყობინებებისთვის',
      copy_link: 'ლინკის კოპირება',
      open_app: 'გახსნა',
      diag_accordion: 'ინჟინერია და ხედვის დიაგნოსტიკა',
      model_label: 'AI მოდელი',
      video_source_label: 'ვიდეო წყარო',
      waiter_engine: 'მიმტანის ამოცნობა',
      tracker_label: 'ტრეკერი',
      conf_label: 'Confidence',
      iou_label: 'IoU / NMS',
      raw_boxes_label: 'OpenCV ბოქსების ჩვენება (Raw Stream გამორთვა)',
      trails_label: 'მოძრაობის ტრეილები',
      save_apply: 'შენახვა და გამოყენება',
      close: 'დახურვა',

      analytics_title: 'დარბაზის ეფექტურობა და ანალიტიკა',
      analytics_subtitle: 'რეალური მონაცემები SQLite ისტორიიდან (history/saloon.db)',
      stat_sessions: 'დასრულებული ვიზიტები',
      stat_stay: 'საშ. ვიზიტის დრო',
      stat_waiter_delay: 'საშ. მიმტანის მოლოდინი',
      stat_reset_delay: 'დასუფთავების შეყოვნება',
      stat_utilization: 'ადგილების დატვირთვა',
      stat_sla: 'SLA შესაბამისობა',
      stat_peak: 'პიკური საათები',
      chart_title: 'სტუმართა სესიები საათების მიხედვით',

      app_title: 'მიმტანის ასისტენტი',
      live_sync: 'ცოცხალი კავშირი',
      connecting: 'კავშირი...',
      reconnecting: 'ხელახლა კავშირი',
      station_filter_all: 'ყველა სექცია',
      feed_title: 'აქტიური მოთხოვნები',
      feed_count: 'აქტიური',
      feed_empty_title: 'ყველაფერი წესრიგშია',
      feed_empty_sub: 'დაუყოვნებლივი მოთხოვნები არ არის',
      summoned_title: 'სტუმარი გიძახით',
      overdue_title: 'SLA გადაცილება',
      needs_reset_title: 'მაგიდა დასასუფთავებელია',
      on_it: 'მივდივარ!',
      attend: 'მომსახურება',
      mark_clean: 'მზადაა ✓',
      claimed_title: 'თქვენ მიიღეთ შეკვეთა',
      claimed_sub: 'გზაში ხართ',
      view_frame: 'კადრის ნახვა',
      hide_frame: 'დამალვა',
      overview_title: 'დარბაზის მიმოხილვა',
      table_count: 'მაგიდა',
      no_tables: 'მაგიდები არ არის კონფიგურირებული',
      events_title: 'ბოლო მოვლენები',
      no_events: 'მოვლენები ჯერ არ არის',
      sound_title: 'ხმოვანი შეტყობინებები',
      sound_sub: 'ჩართეთ ხმა მყისიერი სიგნალებისთვის',
      sound_enable: 'ჩართვა',
      toast_claimed: 'მაგიდა მიღებულია!',
      toast_clean: 'მაგიდა მონიშნულია სუფთად',
      toast_copied: 'ბმული დაკოპირდა',
      toast_error: 'შეცდომა — სცადეთ თავიდან'
    },
    en: {
      brand_sub: 'Spatial Intelligence',
      nav_dashboard: 'Dashboard',
      nav_calibration: 'Zone Calibration',
      nav_analytics: 'Analytics',
      nav_settings: 'Settings',
      nav_waiter: 'Waiter App',
      rail_live: 'Live',
      rail_zones: 'Zones',
      rail_reports: 'Reports',
      rail_waiter: 'Waiter',
      rail_settings: 'Settings',
      rail_link: 'Link',
      confirm_delete_table: 'Delete this table?',
      save_failed: 'Save failed. Your changes are not stored on the server. Try "Save All Changes" again.',

      kpi_occupancy: 'Occupancy',
      kpi_occupancy_sub: '{n} / {m} tables',
      kpi_guests: 'Seated Guests',
      kpi_guests_sub: '{n} / {m} seats',
      kpi_alerts: 'Attention Needed',
      kpi_alerts_sub: 'Summon or SLA',
      kpi_clean: 'Pending Reset',
      kpi_clean_sub: 'Awaiting busboy',
      kpi_next_table: 'Next Available',
      kpi_next_sub: 'Longest dining',
      kpi_next_none: 'None',

      room_title: 'Main Hall',
      android_cam_label: '📱 Android Camera',
      android_cam_connect: 'Connect',
      view_matrix: '🌐 All Rooms',
      view_live: 'Live Feed',
      view_floorplan: '2D Floorplan',
      filter_all: 'All',
      filter_attention: '⚠ Attention',
      calib_camera_label: 'Camera:',
      cam_switcher_label: 'Cameras / Rooms',
      matrix_single_banner: 'Single Camera Mode active — other channels are paused',
      matrix_enable_multi: 'Enable Multi-Cam',
      cam_paused: 'PAUSED',
      cam_offline: 'OFFLINE',
      cam_live: 'LIVE',
      filter_this_cam: '🎯 This Room',
      auto_focus_single: 'Smart GPU Focus: 1 source only in Live View',
      auto_focus_single_desc: 'Automatically pauses other feeds in Live View to save CPU/GPU; wakes all in Matrix',
      mode_pill_single: '1 CH · FOCUS',
      mode_pill_multi: '{n} CH · MULTI',
      privacy_on: 'Privacy Blur: ON',
      privacy_off: 'Privacy Blur',
      trackers_btn: 'Trackers',
      trackers_toggle: 'Luxury Tracking Frames',
      trackers_toggle_desc: 'Minimalist vector corner brackets for guests and waiters',
      diagnostics_tip: 'Diagnostics (Shift+D)',
      fullscreen: 'Fullscreen',

      sidetab_tables: 'Tables',
      sidetab_events: 'Activity',
      goto_calibration: 'Calibrate →',
      reset_live_btn: 'Reset',
      reset_live_tip: 'Reset live guest counts & timers',
      reset_history_btn: 'Clear History',
      reset_history_confirm: 'Clear stored analytics history?',
      capacity_any_hint: 'Pick preset or enter any number of seats',
      seats_unit: 'seats',
      iou_opt_hint: 'IoU / NMS (Optimal: 0.50)',
      event_placeholder: 'System ready. Monitoring floor activity in real time...',
      act_filter_all: 'All',
      act_filter_waiter: '📱 Waiter Dispatches',
      act_waiter_synced: 'Waiter App Synced',
      act_badge_waiter_app: '📱 → Waiter App',
      act_t_seated: 'Guests Seated',
      act_t_late: 'Additional Guest',
      act_t_waiter: 'Waiter Attended',
      act_t_call: 'Patron Summoned Waiter',
      act_t_overdue: 'SLA Threshold Reached',
      act_t_clean: 'Table Needs Reset',
      act_t_cleaned: 'Table Marked Clean',
      act_t_ack: 'Alert Acknowledged',
      act_t_reset: 'Floor Counters Reset',

      status_free: 'Vacant',
      status_occupied: 'Occupied',
      status_call: '✋ Summon',
      status_seating: 'Seating...',
      status_alert: 'Overdue SLA',
      status_clean: 'Needs Reset',
      desc_free: 'Ready for incoming guests',
      desc_call: 'Patron requesting server assistance',
      desc_seating: 'Confirming seated guests',
      desc_alert: 'No waiter arrival (> {sec}s)',
      desc_occupied_waiter: 'Waiter attended • Dining active',
      desc_occupied_wait: 'Awaiting greeting',
      desc_clean: 'Vacated • Awaiting table reset',
      seats_ratio: '{n} / {cap} seats',
      waiter_checked: 'Waiter ✓',
      acknowledge_btn: 'Acknowledge ✓',
      mark_ready: 'Mark Clean ✓',
      edit_zone: 'Edit Zone',
      elapsed: 'Elapsed:',
      sla_progress: '{pct}% • {sec}s SLA',
      waiter_arrived: 'Service confirmed',
      no_zones_title: 'No tables configured',
      config_wizard: 'Add First Table',

      calib_title: '1-Step Smart Calibration',
      calib_hint: 'Outline only the tabletop surface (min 3 points) — Seating and Waiter service rings auto-generate. Drag any vertex to refine around walls.',
      refresh_snapshot: 'Refresh Frame',
      ring_mode_auto: 'Auto Rings',
      ring_mode_surface: 'Tabletop',
      ring_mode_seating: 'Seating',
      ring_mode_waiter: 'Waiter',
      table_name_label: 'Table Name',
      table_name_placeholder: 'e.g., Table 1',
      station_label: 'Station / Section',
      capacity_label: 'Seat Capacity',
      seating_pad_label: 'Seating Ring Margin',
      waiter_pad_label: 'Waiter Halo Margin',
      zone_color_label: 'Accent Color',
      save_table: 'Save Table ✓',
      update_table: 'Update Table ✓',
      undo_point: 'Undo Point',
      clear: 'Clear',
      cancel_edit: 'Cancel',
      configured_tables: 'Configured Tables',
      tables_count: '{n} tables',
      save_all_zones: 'Save All Changes',
      zones_saved: 'Zones saved',
      alert_min_points: 'Please click at least 3 corners around the tabletop.',

      settings_title: 'Venue & Service Configuration',
      settings_subtitle: 'Hospitality presets, SLA goals, and staff integrations',
      op_mode_label: 'Operation Mode',
      op_mode_single: '🎯 Single Camera (Sponsor Demo)',
      op_mode_single_desc: 'Maximum FPS — decodes and tracks 1 active camera only',
      op_mode_multi: '🌐 Multi-Camera (All Channels)',
      op_mode_multi_desc: 'Runs all enabled channels from cameras.json concurrently',
      op_mode_active_cam: 'Active Camera',
      gpu_perf_title: 'GPU & Channel Optimization (GTX 1660 Ti)',
      gpu_profile_eco: '🔋 Eco (6GB Safe)',
      gpu_profile_eco_desc: '5 FPS • 512px • Idle Save • 960p Decode',
      gpu_profile_bal: '⚖️ Balanced (7 Cams)',
      gpu_profile_bal_desc: '7 FPS • 640px • Focus Boost • Batch 7',
      gpu_profile_rush: '⚡ Rush Precision',
      gpu_profile_rush_desc: '10 FPS • 640px • ROI Crop • 2 FPS Matrix',
      gpu_target_fps: 'AI Rate / Channel',
      gpu_focus_boost: 'Focused Camera Boost',
      gpu_eco_idle: 'Idle Room Throttle',
      gpu_motion_gate: 'Motion Gate (Skip Static)',
      gpu_roi_crop: 'ROI Auto-Crop (Tables)',
      gpu_imgsz: 'Inference Size (imgsz)',
      gpu_batch: 'GPU Batch Size',
      gpu_precision: 'Compute Precision',
      gpu_decode_cap: 'Decode Width Cap',
      gpu_jpeg_q: 'JPEG Quality',
      gpu_matrix_fps: 'Matrix Refresh',
      gpu_benchmark_btn: '⚡ Benchmark FP16 vs FP32',
      gpu_trt_btn: 'TensorRT Export',
      channels_mgr_title: 'Channels & Cameras Manager (7+ Feeds)',
      channels_add_btn: '+ Add Channel',
      channels_save_btn: 'Save',
      channels_preview_btn: 'Frame',
      preset_label: 'Venue Profile (1-Click)',
      preset_fine_dining: 'Fine Dining',
      preset_fine_dining_desc: 'Patient pace • 12s seating • 0.6s waiter dwell',
      preset_bistro: 'Bistro / Casual',
      preset_bistro_desc: 'Balanced • 10s seating • 0.4s waiter dwell',
      preset_high_turnover: 'Cafe / High-Turnover',
      preset_high_turnover_desc: 'Fast turns • 6s seating • 0.3s waiter dwell',
      sla_timer: 'First Greeting SLA Limit',
      gesture_toggle: 'Hand-Raise Summon',
      gesture_toggle_desc: 'Detect seated guests raising a hand for service',
      privacy_toggle: 'Guest Privacy Blur',
      privacy_toggle_desc: 'Automatically blur guest faces on the live feed',
      n8n_url_label: 'n8n / Telegram Webhook',
      n8n_test: 'Test',
      waiter_qr_title: 'Waiter Companion App (/waiter)',
      waiter_qr_desc: 'Scan with staff mobile devices for live alerts',
      copy_link: 'Copy Link',
      open_app: 'Open',
      diag_accordion: 'Engineering & Vision Diagnostics',
      model_label: 'AI Model',
      video_source_label: 'Video Source',
      waiter_engine: 'Waiter Engine',
      tracker_label: 'Tracker',
      conf_label: 'Confidence',
      iou_label: 'IoU / NMS',
      raw_boxes_label: 'Show OpenCV Debug Boxes (Annotated Stream)',
      trails_label: 'Motion Trails',
      save_apply: 'Save & Apply',
      close: 'Close',

      analytics_title: 'Executive Floor Analytics',
      analytics_subtitle: 'Computed directly from live SQLite session history (history/saloon.db)',
      stat_sessions: 'Completed Sessions',
      stat_stay: 'Avg Stay Duration',
      stat_waiter_delay: 'Avg Greeting Time',
      stat_reset_delay: 'Table Reset Dead Time',
      stat_utilization: 'Seat Utilization',
      stat_sla: 'SLA Compliance',
      stat_peak: 'Peak Window',
      chart_title: 'Sessions by Hour of Day',

      app_title: 'Waiter Companion',
      live_sync: 'LIVE SYNC',
      connecting: 'CONNECTING...',
      reconnecting: 'RECONNECTING',
      station_filter_all: 'All Stations',
      feed_title: 'Active Requests',
      feed_count: 'active',
      feed_empty_title: 'All Clear',
      feed_empty_sub: 'No active calls or overdue tables',
      summoned_title: 'Patron Summon',
      overdue_title: 'Overdue Greeting',
      needs_reset_title: 'Table Needs Reset',
      on_it: "I'm On It",
      attend: 'Attend',
      mark_clean: 'Mark Clean ✓',
      claimed_title: 'Claimed by You',
      claimed_sub: 'En Route',
      view_frame: 'View Snapshot',
      hide_frame: 'Hide Snapshot',
      overview_title: 'Floor Overview',
      table_count: 'tables',
      no_tables: 'No tables configured',
      events_title: 'Recent Activity',
      no_events: 'No events yet',
      sound_title: 'Alert Chimes',
      sound_sub: 'Enable audio for priority service calls',
      sound_enable: 'Enable',
      toast_claimed: 'Table claimed — en route!',
      toast_clean: 'Table marked clean',
      toast_copied: 'Link copied',
      toast_error: 'Action failed — retry'
    }
  };

  var lang = localStorage.getItem('saloon_lang') || 'ge';
  if (lang !== 'ge' && lang !== 'en') lang = 'ge';

  var theme = localStorage.getItem('saloon_theme') || 'dark';
  if (theme !== 'dark' && theme !== 'light') theme = 'dark';

  function t(key, params) {
    var s = (I18N[lang] && I18N[lang][key]) || I18N.en[key] || key;
    if (params) {
      Object.keys(params).forEach(function (k) {
        s = s.split('{' + k + '}').join(String(params[k]));
      });
    }
    return s;
  }

  function applyTheme(next) {
    if (next) {
      theme = next;
      localStorage.setItem('saloon_theme', theme);
    }
    document.documentElement.setAttribute('data-theme', theme);
    document.documentElement.classList.toggle('light', theme === 'light');
    return theme;
  }

  function toggleTheme() {
    return applyTheme(theme === 'dark' ? 'light' : 'dark');
  }

  function applyI18n(root) {
    var scope = root || document;
    document.documentElement.lang = lang === 'ge' ? 'ka' : 'en';
    scope.querySelectorAll('[data-i18n]').forEach(function (el) {
      el.textContent = t(el.getAttribute('data-i18n'));
    });
    scope.querySelectorAll('[data-i18n-placeholder]').forEach(function (el) {
      el.placeholder = t(el.getAttribute('data-i18n-placeholder'));
    });
    scope.querySelectorAll('[data-i18n-title]').forEach(function (el) {
      el.title = t(el.getAttribute('data-i18n-title'));
    });
    scope.querySelectorAll('[data-i18n-tip]').forEach(function (el) {
      el.setAttribute('data-tip', t(el.getAttribute('data-i18n-tip')));
    });
  }

  function setLang(next) {
    if (next !== 'ge' && next !== 'en') return lang;
    lang = next;
    localStorage.setItem('saloon_lang', lang);
    applyI18n();
    return lang;
  }

  function toggleLang() {
    return setLang(lang === 'ge' ? 'en' : 'ge');
  }

  function esc(val) {
    return String(val == null ? '' : val).replace(/[&<>"']/g, function (c) {
      return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c];
    });
  }

  function fmtElapsed(seconds) {
    var sec = Math.max(0, Math.floor(Number(seconds) || 0));
    var h = Math.floor(sec / 3600);
    var m = Math.floor((sec % 3600) / 60);
    var s = sec % 60;
    var mm = String(m).padStart(2, '0');
    var ss = String(s).padStart(2, '0');
    return h > 0 ? h + ':' + mm + ':' + ss : mm + ':' + ss;
  }

  function connectWS(onData, onConnState) {
    var ws = null;
    var delay = 1000;
    var timer = null;
    var url = (location.protocol === 'https:' ? 'wss://' : 'ws://') + location.host + '/ws';

    function open() {
      if (ws && (ws.readyState === WebSocket.OPEN || ws.readyState === WebSocket.CONNECTING)) return;
      if (onConnState) onConnState('connecting', 0);
      try {
        ws = new WebSocket(url);
      } catch (e) {
        retry();
        return;
      }
      ws.onopen = function () {
        delay = 1000;
        if (onConnState) onConnState('live', 0);
      };
      ws.onmessage = function (ev) {
        try {
          var data = JSON.parse(ev.data);
          if (onData) onData(data);
        } catch (e) {}
      };
      ws.onclose = function () { retry(); };
      ws.onerror = function () { try { ws.close(); } catch (e) {} };
    }

    function retry() {
      clearTimeout(timer);
      if (onConnState) onConnState('reconnecting', delay);
      timer = setTimeout(open, delay);
      delay = Math.min(delay * 2, 25000);
    }

    document.addEventListener('visibilitychange', function () {
      if (!document.hidden && (!ws || ws.readyState === WebSocket.CLOSED)) {
        delay = 1000;
        open();
      }
    });

    open();
    return { reconnectNow: function () { delay = 1000; open(); } };
  }

  applyTheme();

  global.Saloon = {
    I18N: I18N,
    t: t,
    getLang: function () { return lang; },
    setLang: setLang,
    toggleLang: toggleLang,
    applyI18n: applyI18n,
    getTheme: function () { return theme; },
    applyTheme: applyTheme,
    toggleTheme: toggleTheme,
    esc: esc,
    fmtElapsed: fmtElapsed,
    connectWS: connectWS
  };
})(window);
